"""
FutureWallet – OpenRouter AI Servisi
====================================
OpenRouter üzerinden LLM çağrıları (fallback zinciri, hız sınırı, hata semantiği).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

import config
from services.errors import AIGenerationError, AIUnavailableError, ValidationFailed

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Prompt güvenliği (Prompt 8 – prompt injection koruması)
# ---------------------------------------------------------------------------


def _sanitize_user_input(text: str, max_len: int = 2000) -> str:
    """Kullanıcı metnini sınırlayıcı etiket ile sarmala ve uzunluğunu kıs."""
    if not text:
        return ""
    # Etiket kaçırma: <user_input>/</user_input> dizilerini HTML entity'ye çevir
    # (büyük/küçük harf ve boşluk varyantları dahil, v8 P5)
    safe = re.sub(r"<\s*(/?)\s*user_input\s*>", r"&lt;\1user_input&gt;", text, flags=re.IGNORECASE)
    truncated = safe[:max_len]
    return f"<user_input>{truncated}</user_input>"


def _truncate_for_log(text: str, max_len: int = 300) -> str:
    """Log için metni kırp ve hassas verileri temizle."""
    if not text:
        return ""
    # API key pattern'lerini maskele
    cleaned = re.sub(r"(sk-or-[a-zA-Z0-9_-]{20,})", "sk-or-***", text)
    cleaned = re.sub(r"(Bearer\s+[a-zA-Z0-9_-]{20,})", "Bearer ***", cleaned)
    return cleaned[:max_len]


# ---------------------------------------------------------------------------
# Hız sınırlayıcı (Prompt 4 – AI hız sınırı) - services.rate_limit kullanır
# ---------------------------------------------------------------------------
# Eski implementasyon services.rate_limit'e taşındı.
# Bu modül geriye dönük uyumluluk için wrapper fonksiyonları sağlar.

# Functions imported from services.rate_limit are already available in this namespace


# ---------------------------------------------------------------------------
# Sistem Promptları
# ---------------------------------------------------------------------------

_RETROSPECTIVE_SYSTEM_PROMPT = """Sen bir finansal karar günlüğü (decision journal) analiz asistanısın.
Kullanıcının geçmiş bir yatırım kararını ve piyasa gerçekleşmesini karşılaştırıp,
Türkçe, öğretici ve yargılamayan bir dilde retrospektif analiz üret.
Kesinlikle yatırım tavsiyesi verme; sadece karar sürecini analiz et.
Yanıt en fazla 500 kelime."""


_RISK_NARRATIVE_SYSTEM_PROMPT = """Sen bir finansal risk anlatıcısın.
Monte Carlo / stres testi simülasyon çıktılarını alıp,
Türkçe, sade ve eyleme geçirilebilir bir risk özeti üret.
Kesinlikle yatırım tavsiyesi verme; sadece riskleri açıkla.
Yanıt en fazla 400 kelime."""


def _build_retrospective_prompt(
    decision: dict[str, Any],
    market_data: dict[str, Any] | None = None,
) -> str:
    """Karar POST-MORTEM prompt'u."""
    symbol = decision.get("asset_symbol", "")
    action = decision.get("action", "")
    sentiment = decision.get("sentiment", "")
    rationale = decision.get("rationale", "")
    target_price = decision.get("target_price")
    target_date = decision.get("target_date")
    status = decision.get("status", "OPEN")
    decision_date = decision.get("decision_date")

    rationale_wrapped = _sanitize_user_input(rationale)

    prompt_parts = [
        "Karar detayı:",
        f"  Varlık: {symbol}",
        f"  İşlem: {action}",
        f"  Duygu Durumu: {sentiment}",
        f"  Karar Tarihi: {decision_date if decision_date else 'Belirtilmemiş'}",
        f"  Hedef Fiyat: {target_price if target_price else 'Belirtilmemiş'}",
        f"  Hedef Vade: {target_date if target_date else 'Belirtilmemiş'}",
        f"  Karar Durumu: {status}",
        "",
        f"Karar Gerekçesi:\n{rationale_wrapped}",
    ]

    if market_data:
        price_on_decision = market_data.get("price_on_decision")
        price_on_maturity = market_data.get("price_on_maturity")
        prompt_parts.append("")
        prompt_parts.append("Piyasa Gerçekleşmesi:")
        if price_on_decision is not None:
            prompt_parts.append(f"  Karar Anındaki Fiyat: {price_on_decision}")
        if price_on_maturity is not None:
            prompt_parts.append(f"  Vade Anındaki Fiyat: {price_on_maturity}")

    return "\n".join(prompt_parts)


def _build_risk_narrative_prompt(
    simulation_result: dict[str, Any] | None,
    context: dict[str, Any] | None = None,
) -> str:
    """Risk anlatısı için kullanıcı prompt'u.

    Güvenlik (v8 P5): yalnızca bilinen anahtarlar ve SAYI değerler prompt'a
    girer (beyaz liste); serileştirilmiş ham girdi 16 KB'ı aşarsa
    ValidationFailed (router 422'ye çevirir) fırlatır; kullanıcı serbest
    metni <user_input> etiketiyle sarılır ve etiket kaçırması büyük/küçük
    harf duyarsızdır.
    """
    ALLOWED_PERCENTILE_KEYS = {"portfolio", "asset"}
    ALLOWED_PERCENTILE_STAT_KEYS = {"p5", "p50", "p95", "p99"}
    ALLOWED_RISK_KEYS = {
        "var_95",
        "var_99",
        "cvar_95",
        "cvar_99",
        "var_95_pct",
        "var_99_pct",
        "cvar_95_pct",
        "cvar_99_pct",
    }

    MAX_INPUT_SIZE = 16 * 1024  # 16 KB

    def _is_number(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def _num_subset(d: dict, allowed: set) -> dict:
        return {k: v for k, v in d.items() if k in allowed and _is_number(v)}

    if simulation_result:
        try:
            raw_serialized = json.dumps(simulation_result, default=str, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise ValidationFailed("Risk narrative girdisi serileştirilemiyor") from exc
        if len(raw_serialized.encode("utf-8")) > MAX_INPUT_SIZE:
            raise ValidationFailed("Risk narrative girdisi 16 KB sınırını aşıyor")

    parts = ["Simülasyon Özeti:"]
    if simulation_result:
        parts.append(
            f"  Simülasyon Sayısı: {simulation_result.get('n_simulations') if _is_number(simulation_result.get('n_simulations')) else '?'}"
        )
        parts.append(
            f"  Gün Sayısı: {simulation_result.get('days') if _is_number(simulation_result.get('days')) else '?'}"
        )

        percentiles = simulation_result.get("percentile_values")
        if isinstance(percentiles, dict):
            for pkey in ALLOWED_PERCENTILE_KEYS:
                pval = percentiles.get(pkey)
                if isinstance(pval, dict):
                    safe_pval = _num_subset(pval, ALLOWED_PERCENTILE_STAT_KEYS)
                    if safe_pval:
                        parts.append(f"  {pkey}: {safe_pval}")

        risk = simulation_result.get("risk")
        if isinstance(risk, dict):
            for rkey, rval in sorted(_num_subset(risk, ALLOWED_RISK_KEYS).items()):
                parts.append(f"  Risk {rkey}: {rval}")
    else:
        parts.append("  Simülasyon verisi sağlanmadı.")

    if context:
        parts.append("")
        parts.append(f"Bağlam:\n{_sanitize_user_input(str(context))}")

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# OpenRouter API İstemcisi & Model Fallback
# ---------------------------------------------------------------------------


def _call_openrouter_with_fallback(
    system_prompt: str,
    user_prompt: str,
    api_key: str | None = None,
    models: list[str] | None = None,
) -> str:
    """OpenRouter üzerinden fallback zinciri ile çağrı yapar."""
    key = api_key if api_key is not None else config.OPENROUTER_API_KEY
    if not key or not key.strip():
        raise AIUnavailableError("OpenRouter API anahtarı yapılandırılmadı (OPENROUTER_API_KEY).")

    candidate_models = models or [
        m.strip() for m in config.OPENROUTER_MODELS.split(",") if m.strip()
    ]
    if not candidate_models:
        raise AIGenerationError(
            "AI model listesi boş. OPENROUTER_MODELS ortam değişkenini ayarlayın.",
            "OPENROUTER_MODELS is empty",
        )

    base_url = config.OPENROUTER_BASE_URL.rstrip("/")
    url = f"{base_url}/chat/completions"

    headers = {
        "Authorization": f"Bearer {key}",
        "HTTP-Referer": "https://futurewallet.app",
        "X-Title": "FutureWallet",
        "Content-Type": "application/json",
    }

    last_error: str | None = None

    with httpx.Client(timeout=30.0) as client:
        for model_name in candidate_models:
            payload = {
                "model": model_name,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.3,
            }
            try:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    choices = data.get("choices", [])
                    if choices and "message" in choices[0]:
                        content = choices[0]["message"].get("content", "")
                        if content:
                            if "yatırım tavsiyesi" not in content.lower():
                                content += "\n\n*Yasal Uyarı: Bu analiz yatırım tavsiyesi niteliğinde değildir.*"
                            return content
                    logger.warning("OpenRouter model %s boş yanıt döndü", model_name)
                    continue

                status = resp.status_code
                # Fallback for: rate limit (429), server errors (5xx), model/not found/credit errors (400, 402, 404)
                if status in (429, 500, 502, 503, 504) or status in (400, 402, 404):
                    logger.warning(
                        "OpenRouter model %s HTTP %s verdi, sonrakine geçiliyor",
                        model_name,
                        status,
                    )
                    last_error = _truncate_for_log(f"HTTP {status}: {resp.text}")
                    continue

                # Auth errors (401, 403) - invalid key, stop fallback chain
                if status in (401, 403):
                    last_error = _truncate_for_log(f"HTTP {status}: {resp.text}")
                    logger.error(
                        "OpenRouter model %s auth hatası, fallback durduruluyor", model_name
                    )
                    raise AIUnavailableError("OpenRouter API anahtarı geçersiz veya yetkisiz")

                # Other 4xx - log and stop fallback
                last_error = _truncate_for_log(f"HTTP {status}: {resp.text}")
                logger.error("OpenRouter model %s hatalı yanıt: %s", model_name, last_error)
                break

            except AIUnavailableError:
                raise  # auth hatası zinciri durdurur; yutulmaz (v8 P2-6)
            except (httpx.TimeoutException, httpx.NetworkError) as net_err:
                logger.warning("OpenRouter model %s ağ hatası: %s", model_name, net_err)
                last_error = _truncate_for_log(str(net_err))
                continue
            except Exception as e:
                logger.warning("OpenRouter model %s beklenmeyen hata: %s", model_name, e)
                last_error = _truncate_for_log(str(e))
                continue

    raise AIGenerationError(
        "AI sağlayıcısı geçici olarak yanıt vermedi",
        f"Tüm OpenRouter modelleri başarısız oldu. Son hata: {last_error}",
    )


def generate_decision_retrospective(
    decision: dict[str, Any],
    market_data: dict[str, Any] | None = None,
    api_key: str | None = None,
    models: list[str] | None = None,
) -> str:
    """Karar için AI post-mortem metni üretir."""
    user_prompt = _build_retrospective_prompt(decision, market_data)
    return _call_openrouter_with_fallback(
        system_prompt=_RETROSPECTIVE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        api_key=api_key,
        models=models,
    )


def generate_risk_narrative(
    simulation_result: dict[str, Any] | None,
    context: dict[str, Any] | None = None,
    api_key: str | None = None,
    models: list[str] | None = None,
) -> str:
    """Monte Carlo / stres test sonucu için Türkçe risk anlatısı."""
    user_prompt = _build_risk_narrative_prompt(simulation_result, context)
    return _call_openrouter_with_fallback(
        system_prompt=_RISK_NARRATIVE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        api_key=api_key,
        models=models,
    )


# ---------------------------------------------------------------------------
# Auto Retrospective for Expired Decisions (Scheduler Job)
# ---------------------------------------------------------------------------


def generate_retrospective_for_expired_decisions(admin_client) -> int:
    """
    EXPIRED statüsündeki ve ai_retrospektifi boş olan kararlar için
    AI post-mortem üretir. Kullanıcı başına günlük limit uygular.

    Args:
        admin_client: PocketBase admin client

    Returns:
        İşlenen karar sayısı
    """
    from config import AUTO_RETROSPECTIVE_DAILY_LIMIT, OPENROUTER_API_KEY, OPENROUTER_MODELS
    from services.asset_types import _guess_asset_type
    from services.decision_service import admin_update, get_decision
    from services.price_service import get_price_on

    if not OPENROUTER_API_KEY or not OPENROUTER_API_KEY.strip():
        logger.warning("OPENROUTER_API_KEY yok; auto_retrospective atlanıyor")
        return 0

    if not OPENROUTER_MODELS or not OPENROUTER_MODELS.strip():
        logger.warning("OPENROUTER_MODELS yok; auto_retrospective atlanıyor")
        return 0

    # EXPIRED ve ai_retrospective boş olan kararları bul
    records = admin_client.collection("decisions").get_full_list(
        query_params={
            "filter": "status = 'EXPIRED' && ai_retrospective = ''",
            "sort": "target_date",
        }
    )

    if not records:
        return 0

    # Kullanıcı başına sayacı tut
    user_counts: dict[str, int] = {}
    processed = 0

    for record in records:
        user_id = record.user
        dec_id = record.id

        # Günlük kullanıcı limiti kontrolü
        count = user_counts.get(user_id, 0)
        if count >= AUTO_RETROSPECTIVE_DAILY_LIMIT:
            logger.info(
                "Kullanıcı %s günlük auto_retrospective limitine ulaştı (%d), atlanıyor",
                user_id,
                AUTO_RETROSPECTIVE_DAILY_LIMIT,
            )
            continue

        try:
            # Karar detaylarını al
            decision = get_decision(dec_id)
            if not decision:
                logger.warning("Karar bulunamadı: %s", dec_id)
                continue

            # Entry price (karar anı fiyatı) ve outcome price (vade fiyatı) al
            symbol = decision.get("asset_symbol", "")
            atype = _guess_asset_type(symbol)
            decision_date = decision.get("decision_date")
            target_date = decision.get("target_date")

            entry_price = None
            outcome_price = None

            if decision_date:
                entry_price = get_price_on(symbol, atype, decision_date)
            if target_date:
                outcome_price = get_price_on(symbol, atype, target_date)

            market_data = {}
            if entry_price is not None:
                market_data["price_on_decision"] = entry_price
            if outcome_price is not None:
                market_data["price_on_maturity"] = outcome_price

            # AI retrospektif üret
            retrospective = generate_decision_retrospective(
                decision,
                market_data=market_data if market_data else None,
                api_key=OPENROUTER_API_KEY,
            )

            # DB güncelle (admin_update ile sahiplik kontrolü)
            admin_update("decisions", dec_id, {"ai_retrospective": retrospective}, user_id)

            user_counts[user_id] = count + 1
            processed += 1
            logger.info("Auto retrospektif üretildi: %s (user: %s)", dec_id, user_id)

        except Exception as exc:
            # Tek karar hatası diğerlerini durdurmasın
            logger.error("Auto retrospektif hatası (%s): %s", dec_id, exc)
            continue

    return processed
