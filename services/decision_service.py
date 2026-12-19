"""
FutureWallet – Karar Günlüğü Servisi (Decision Journal) – PocketBase
=======================================================================
Yatırımcının alınan stratejik kararlarını kaydeder, duygu durumlarını
tag'ler, hedef fiyat/vade gerçekleşme kontrolü yapar ve AI post-mortem
mantığına alan açar.

PocketBase `decisions` koleksiyonu üzerinde çalışır (services.pb üzerinden).
MVP §3.2, Prompt 3, 5, 7, 13 ile tam uyumlu.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import config
from services.ai_service import (
    AIGenerationError,
    AIUnavailableError,
    generate_decision_retrospective,
)
from services.asset_types import _guess_asset_type
from services.enums import (
    ACTION_ALLOWED,
    SENTIMENT_ALLOWED,
    STATUS_ALLOWED,
)
from services.errors import ForbiddenError, NotFoundError, ValidationFailed
from services.multi_asset_manager import AssetManager
from services.pb import (
    admin_create,
    admin_delete,
    admin_update,
    ensure_user_filter,
    get_admin_client,
    get_client,
    pb_compare,
    pb_eq,
    pb_filter,
)
from services.utils import parse_optional_positive_float, utc_today

logger = logging.getLogger(__name__)


def _parse_pb_date(value: Any) -> date | None:
    """PB DateTime/Timestamp string ("YYYY-MM-DD[ HH:MM:SS(.mmmZ)]") veya datetime → date.

    Eski hali boşluklu PB formatını ve datetime nesnesi olan `created` alanını None'a
    düşürüyordu; EXPIRED job'ı bu yüzden hiç karar bulamıyordu (test_expiry_e2e).
    """
    if not value:
        return None
    date_getter = getattr(value, "date", None)
    if callable(date_getter):
        return date_getter()
    try:
        return date.fromisoformat(str(value).replace(" ", "T").split("T")[0])
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# 1. create_decision
# ---------------------------------------------------------------------------


def _validate_decision_inputs(
    action: str,
    sentiment: str | None,
    decision_date: date | None,
    transaction_id: str | None,
    user_id: str,
) -> tuple[str, str | None]:
    """Validate decision inputs and return normalized action, sentiment."""
    if decision_date is not None and decision_date > utc_today():
        raise ValidationFailed("decision_date gelecekte olamaz")

    action_upper = action.upper()
    if action_upper not in ACTION_ALLOWED:
        raise ValidationFailed(f"action: {action!r} — allowed: {ACTION_ALLOWED}")

    sentiment_upper: str | None = None
    if sentiment is not None:
        sentiment_upper = sentiment.upper()
        if sentiment_upper not in SENTIMENT_ALLOWED:
            raise ValidationFailed(f"sentiment: {sentiment!r} — allowed: {SENTIMENT_ALLOWED}")

    if transaction_id:
        client = get_client()
        try:
            tx = client.collection("transactions").get_one(transaction_id)
            if getattr(tx, "user", None) != user_id:
                raise ForbiddenError("Transaction does not belong to user")
        except ForbiddenError:
            raise
        except Exception as e:
            from pocketbase.errors import ClientResponseError

            if isinstance(e, ClientResponseError) and e.status == 404:
                raise ValidationFailed("Transaction not found")
            raise ValidationFailed("Transaction not found")

    return action_upper, sentiment_upper


def _create_shadow_if_needed(
    track_shadow: bool,
    action_upper: str,
    user_id: str,
    decision_dict: dict,
    asset_symbol: str,
    decision_date: date | None,
    transaction_id: str | None,
) -> None:
    """Create shadow position if track_shadow is True and action is BUY/SELL."""
    if not (track_shadow and action_upper in ("BUY", "SELL")):
        return

    from services.counterfactual_service import create_shadow_position

    shadow_type = "HELD_INSTEAD" if action_upper == "SELL" else "BOUGHT_INSTEAD"

    # İşlem detaylarını al (quantity, price) - track_shadow için
    tx_quantity: float | None = None
    tx_price: float | None = None
    if transaction_id:
        client = get_client()
        try:
            tx = client.collection("transactions").get_one(transaction_id)
            tx_quantity = float(getattr(tx, "quantity", 0) or 0)
            tx_price = float(getattr(tx, "price", 0) or 0)
        except Exception:
            pass  # İşlem bulunamazsa None kalır

    try:
        create_shadow_position(
            user_id=user_id,
            decision_id=decision_dict["id"],
            asset_symbol=asset_symbol,
            shadow_type=shadow_type,
            entry_date=decision_date or utc_today(),
            entry_price=tx_price,
            quantity=tx_quantity,
            asset_type=_guess_asset_type(asset_symbol),
        )
    except Exception:
        # Shadow creation failure shouldn't fail the decision
        logger.warning("Shadow position creation failed for decision %s", decision_dict["id"])


def create_decision(
    user_id: str,
    asset_symbol: str,
    action: str,
    rationale: str | None = None,
    sentiment: str | None = None,
    target_price: float | None = None,
    target_date: date | None = None,
    decision_date: date | None = None,
    transaction_id: str | None = None,
    track_shadow: bool = False,
) -> dict:
    """Yeni bir karar kaydı oluşturur."""
    action_upper, sentiment_upper = _validate_decision_inputs(
        action, sentiment, decision_date, transaction_id, user_id
    )

    data: dict[str, Any] = {
        "asset_symbol": asset_symbol.upper(),
        "action": action_upper,
        "rationale": rationale,
        "sentiment": sentiment_upper,
        "target_price": target_price,
        "target_date": target_date.isoformat() if target_date else None,
        "decision_date": decision_date.isoformat() if decision_date else None,
        "status": "OPEN",
    }
    if transaction_id:
        data["transaction"] = transaction_id

    record = admin_create("decisions", data, user_id)
    decision_dict = decision_to_dict(record)

    _create_shadow_if_needed(
        track_shadow,
        action_upper,
        user_id,
        decision_dict,
        asset_symbol,
        decision_date,
        transaction_id,
    )

    return decision_dict


# ---------------------------------------------------------------------------
# 2. get_decision
# ---------------------------------------------------------------------------


def get_decision(decision_id: str) -> dict:
    """ID ile tek karar. Bulunamazsa NotFoundError."""
    client = get_client()
    try:
        record = client.collection("decisions").get_one(decision_id)
        return decision_to_dict(record)
    except Exception as e:
        # PocketBase get_one raises ClientResponseError with status 404 for not found
        from pocketbase.errors import ClientResponseError

        if isinstance(e, ClientResponseError) and e.status == 404:
            raise NotFoundError(f"Karar bulunamadı: {decision_id}") from e
        raise NotFoundError(f"Karar bulunamadı: {decision_id}") from e


# ---------------------------------------------------------------------------
# 3. list_decisions
# ---------------------------------------------------------------------------


def list_decisions(
    status: str | None = None,
    sentiment: str | None = None,
    asset_symbol: str | None = None,
    action: str | None = None,
    target_date_from: date | None = None,
    target_date_to: date | None = None,
    limit: int | None = None,
    order_by_date_desc: bool = True,
    user_id: str | None = None,
) -> list[dict]:
    """Filtrelenmiş karar listesi."""
    client = get_client()
    decisions = client.collection("decisions")

    conditions = []
    if user_id:
        conditions.append(pb_eq("user", user_id))
    if status is not None:
        conditions.append(pb_eq("status", status.upper()))
    if sentiment is not None:
        conditions.append(pb_eq("sentiment", sentiment.upper()))
    if asset_symbol is not None:
        conditions.append(pb_eq("asset_symbol", asset_symbol.upper()))
    if action is not None:
        conditions.append(pb_eq("action", action.upper()))
    if target_date_from is not None:
        conditions.append(pb_compare("target_date", ">=", target_date_from.isoformat()))
    if target_date_to is not None:
        conditions.append(pb_compare("target_date", "<=", target_date_to.isoformat()))

    query_params: dict[str, Any] = {}
    if conditions:
        query_params["filter"] = pb_filter(conditions)

    sort = "-created" if order_by_date_desc else "+created"
    query_params["sort"] = sort

    if limit is not None and limit <= 500:
        res = decisions.get_list(page=1, per_page=limit, query_params=query_params)
        records = res.items
    else:
        records = decisions.get_full_list(batch=200, query_params=query_params)
        if limit is not None:
            records = records[:limit]

    return [decision_to_dict(r) for r in records]


# ---------------------------------------------------------------------------
# 4. update_decision
# ---------------------------------------------------------------------------


def update_decision(
    user_id: str,
    decision_id: str,
    rationale: str | None = None,
    sentiment: str | None = None,
    target_price: float | None = None,
    target_date: date | None = None,
) -> dict:
    """Karar alanlarını günceller (sadece kullanıcı alanları: rationale, sentiment, target_price, target_date)."""
    body: dict[str, Any] = {}
    if rationale is not None:
        body["rationale"] = rationale
    if sentiment is not None:
        sentiment_upper = sentiment.upper()
        if sentiment_upper not in SENTIMENT_ALLOWED:
            raise ValueError(f"sentiment: {sentiment!r} — allowed: {SENTIMENT_ALLOWED}")
        body["sentiment"] = sentiment_upper
    if target_price is not None:
        body["target_price"] = target_price
    if target_date is not None:
        body["target_date"] = target_date.isoformat() if target_date else None

    try:
        updated = admin_update("decisions", decision_id, body, user_id)
        return decision_to_dict(updated)
    except PermissionError:
        raise ForbiddenError("Bu kararı güncelleme yetkiniz yok")
    except Exception as e:
        from pocketbase.errors import ClientResponseError

        if isinstance(e, ClientResponseError):
            if e.status == 404:
                raise NotFoundError(f"Karar bulunamadı: {decision_id}") from e
            if e.status == 403:
                raise ForbiddenError("Bu kararı güncelleme yetkiniz yok") from e
        raise


# ---------------------------------------------------------------------------
# 5. close_decision (sistem endpoint'i - status yazar)
# ---------------------------------------------------------------------------


def close_decision(
    user_id: str,
    decision_id: str,
    outcome_price: float | None = None,
    as_of: date | None = None,
) -> dict:
    """Kararı REVIEWED/EXPIRED durumuna taşır ve outcome_return_pct, target_hit hesaplar.

    Args:
        user_id: Karar sahibinin ID'si (sahiplik kontrolü için)
        decision_id: Karar ID
        outcome_price: İsteğe bağlı; verilmezse vade/güncel fiyat kullanılır
        as_of: İsteğe bağlı; vade tarihi (EXPIRED kararlar için target_date kullanılır)

    Returns:
        Güncellenmiş karar dict

    Raises:
        NotFoundError: Karar bulunamazsa
        ForbiddenError: Karar kullanıcıya ait değilse
    """
    # Get decision (raises NotFoundError if not found)
    dec = get_decision(decision_id)

    # Verify ownership
    if dec.get("user") != user_id:
        raise ForbiddenError("Bu kararı kapatma yetkiniz yok")

    # Only EXPIRED or OPEN decisions can be closed; already REVIEWED decisions are idempotent
    current_status = dec.get("status", "OPEN")
    if current_status == "REVIEWED":
        # Already closed, return current state
        return dec

    target_d = as_of or dec.get("target_date") or utc_today()
    sym = dec.get("asset_symbol", "")
    atype = _guess_asset_type(sym)

    # Get outcome price (use provided or fetch market price); None kalırsa sonuç hesaplanmaz
    if outcome_price is not None:
        outcome_p: float | None = outcome_price
    else:
        outcome_p = _get_outcome_price(sym, atype, target_d)

    entry_p = _get_entry_price(sym, atype, dec)

    action = dec.get("action", "BUY").upper()
    return_pct, target_hit = _calculate_return_and_target(
        action, entry_p, outcome_p, dec.get("target_price")
    )

    update_fields: dict[str, Any] = {"status": "REVIEWED"}
    if outcome_p is not None:
        update_fields["outcome_price"] = outcome_p
    if return_pct is not None:
        update_fields["outcome_return_pct"] = return_pct
    if target_hit is not None:
        update_fields["target_hit"] = target_hit

    try:
        updated = admin_update("decisions", decision_id, update_fields, user_id)
        return decision_to_dict(updated)
    except Exception as e:
        from pocketbase.errors import ClientResponseError

        if isinstance(e, ClientResponseError):
            if e.status == 404:
                raise NotFoundError(f"Karar bulunamadı: {decision_id}") from e
            if e.status == 403:
                raise ForbiddenError("Bu kararı kapatma yetkiniz yok") from e
        raise


# ---------------------------------------------------------------------------
# 6. decision_to_dict
# ---------------------------------------------------------------------------


def decision_to_dict(record) -> dict:
    """PB decisions record veya dict → flat dict."""
    if isinstance(record, dict):
        return record
    return {
        "id": getattr(record, "id", ""),
        "date": _parse_pb_date(getattr(record, "created", None)),
        "asset_symbol": getattr(record, "asset_symbol", ""),
        "action": getattr(record, "action", ""),
        "rationale": getattr(record, "rationale", None),
        "sentiment": getattr(record, "sentiment", None),
        "target_price": parse_optional_positive_float(getattr(record, "target_price", None)),
        "target_date": _parse_pb_date(getattr(record, "target_date", None)),
        "status": getattr(record, "status", "OPEN"),
        "ai_retrospective": getattr(record, "ai_retrospective", None),
        "transaction_id": getattr(record, "transaction", None),
        "user": getattr(record, "user", None),
        "decision_date": _parse_pb_date(getattr(record, "decision_date", None)),
        "outcome_return_pct": parse_optional_positive_float(
            getattr(record, "outcome_return_pct", None)
        ),
        "outcome_price": parse_optional_positive_float(getattr(record, "outcome_price", None)),
        "target_hit": getattr(record, "target_hit", None),
    }


# ---------------------------------------------------------------------------
# 7. get_sentiment_summary
# ---------------------------------------------------------------------------


def get_sentiment_summary(user_id: str | None = None) -> dict[str, dict]:
    """Her sentiment tag'ına göre karar sayıları, ortalama getiri, hedef tutma oranı."""
    client = get_client()
    query_params: dict[str, Any] = {}
    if user_id:
        query_params["filter"] = pb_eq("user", user_id)
    records = client.collection("decisions").get_full_list(query_params=query_params)
    out = {
        s: {"count": 0, "avg_return_pct": 0.0, "target_hit_rate": 0.0} for s in SENTIMENT_ALLOWED
    }
    for rec in records:
        s = getattr(rec, "sentiment", None)
        if s and s in out:
            out[s]["count"] += 1
            ret = getattr(rec, "outcome_return_pct", None)
            if ret is not None:
                # Ortalama güncelle (incremental)
                n = out[s]["count"]
                out[s]["avg_return_pct"] = ((n - 1) * out[s]["avg_return_pct"] + ret) / n
            th = getattr(rec, "target_hit", None)
            if th is not None:
                n = out[s]["count"]
                out[s]["target_hit_rate"] = (
                    (n - 1) * out[s]["target_hit_rate"] + (1.0 if th else 0.0)
                ) / n
    return out


# ---------------------------------------------------------------------------
# 8. get_status_summary
# ---------------------------------------------------------------------------


def get_status_summary(user_id: str | None = None) -> dict[str, dict]:
    """OPEN / EXPIRED / REVIEWED / CLOSED sayımları, ortalama getiri, hedef tutma oranı."""
    client = get_client()
    decisions = client.collection("decisions")
    query_params: dict[str, Any] = {}
    if user_id:
        query_params["filter"] = pb_eq("user", user_id)
    records = decisions.get_full_list(query_params=query_params)
    out = {s: {"count": 0, "avg_return_pct": 0.0, "target_hit_rate": 0.0} for s in STATUS_ALLOWED}
    for rec in records:
        s = getattr(rec, "status", None)
        if s and s in out:
            out[s]["count"] += 1
            ret = getattr(rec, "outcome_return_pct", None)
            if ret is not None:
                n = out[s]["count"]
                out[s]["avg_return_pct"] = ((n - 1) * out[s]["avg_return_pct"] + ret) / n
            th = getattr(rec, "target_hit", None)
            if th is not None:
                n = out[s]["count"]
                out[s]["target_hit_rate"] = (
                    (n - 1) * out[s]["target_hit_rate"] + (1.0 if th else 0.0)
                ) / n
    return out


# ---------------------------------------------------------------------------
# 8c. get_action_summary
# ---------------------------------------------------------------------------


def get_action_summary(user_id: str | None = None) -> dict[str, dict]:
    """Her action (BUY/SELL/HOLD) için karar sayıları, ortalama getiri, hedef tutma oranı."""
    client = get_client()
    decisions = client.collection("decisions")
    query_params: dict[str, Any] = {}
    if user_id:
        query_params["filter"] = pb_eq("user", user_id)
    records = decisions.get_full_list(query_params=query_params)
    from services.enums import ACTION_ALLOWED

    out = {a: {"count": 0, "avg_return_pct": 0.0, "target_hit_rate": 0.0} for a in ACTION_ALLOWED}
    for rec in records:
        a = getattr(rec, "action", None)
        if a and a in out:
            out[a]["count"] += 1
            ret = getattr(rec, "outcome_return_pct", None)
            if ret is not None:
                n = out[a]["count"]
                out[a]["avg_return_pct"] = ((n - 1) * out[a]["avg_return_pct"] + ret) / n
            th = getattr(rec, "target_hit", None)
            if th is not None:
                n = out[a]["count"]
                out[a]["target_hit_rate"] = (
                    (n - 1) * out[a]["target_hit_rate"] + (1.0 if th else 0.0)
                ) / n
    return out


# ---------------------------------------------------------------------------
# 8b. delete_decision
# ---------------------------------------------------------------------------


def delete_decision(user_id: str, decision_id: str) -> bool:
    """Bir kararı siler (bağlı gölge pozisyonlar da silinir)."""
    try:
        # Önce bağlı gölge pozisyonları sil (admin client ile)
        admin = get_admin_client()
        shadows = admin.collection("shadow_portfolios").get_full_list(
            query_params={"filter": ensure_user_filter(pb_eq("decision", decision_id), user_id)}
        )
        for sp in shadows:
            if getattr(sp, "user", None) == user_id:
                admin.collection("shadow_portfolios").delete(sp.id)

        # Sonra kararı sil
        admin_delete("decisions", decision_id, user_id)
        return True
    except ForbiddenError:
        raise
    except Exception as exc:
        logger.error("Karar silinemedi (%s): %s", decision_id, exc)
        return False


# ---------------------------------------------------------------------------
# 9. check_decision_target
# ---------------------------------------------------------------------------


def check_decision_target(
    user_id: str,
    decision_id: str,
    price_fn: Callable[[str], float | None] | None = None,
) -> dict:
    """Bir kararın hedef fiyat / vade gerçekleşme durumunu kontrol eder (sahiplik kontrolü)."""
    decision = get_decision(decision_id)
    if decision is None:
        return {"error": "decision not found"}

    # Sahiplik kontrolü
    if decision.get("user") != user_id:
        return {"error": "decision not found"}  # 404 yerine hata döndürür, router 404'e çevirir

    if price_fn is None:
        mgr = AssetManager()
        price_fn = lambda sym: mgr.get_price(sym, _guess_asset_type(sym))

    current_price = price_fn(decision["asset_symbol"]) if decision["asset_symbol"] else None

    target_hit: bool | None = None
    if decision["target_price"] is not None and current_price is not None:
        if decision["action"] == "BUY":
            target_hit = current_price >= decision["target_price"]
        elif decision["action"] == "SELL":
            target_hit = current_price <= decision["target_price"]

    target_date_passed = (
        decision["target_date"] is not None and decision["target_date"] < utc_today()
    )

    if decision["status"] == "REVIEWED":
        status_suggestion = "REVIEWED"
    elif target_date_passed:
        status_suggestion = "REVIEWED"
    else:
        status_suggestion = "OPEN"

    return {
        "decision_id": decision_id,
        "asset_symbol": decision["asset_symbol"],
        "action": decision["action"],
        "target_price": decision["target_price"],
        "target_date": decision["target_date"].isoformat() if decision["target_date"] else None,
        "current_price": current_price,
        "target_hit": target_hit,
        "target_date_passed": target_date_passed,
        "status_suggestion": status_suggestion,
    }


def get_decisions_due_for_review() -> list[dict]:
    """Hedef tarihi geçmiş ama henüz REVIEWED edilmemiş kararlar."""
    due: list[dict] = []
    for d in list_decisions(status="OPEN"):
        if d["target_date"] is not None and d["target_date"] < utc_today():
            due.append(d)
    due.sort(key=lambda d: d["target_date"] or date.min)
    return due


def _get_outcome_price(sym: str, atype: str, target_d: date) -> float | None:
    """Get outcome price for symbol at target date."""
    from services.price_service import get_price_on

    return get_price_on(sym, atype, target_d)


def _get_entry_price(sym: str, atype: str, dec: dict) -> float | None:
    """Get entry price from decision date/created or target_price."""
    from services.price_service import get_price_on

    entry_basis = dec.get("decision_date") or dec.get("date")
    if entry_basis:
        entry_p = get_price_on(sym, atype, entry_basis)
        if entry_p is not None:
            return entry_p
    return dec.get("target_price")


def _calculate_return_and_target(
    action: str,
    entry_p: float | None,
    outcome_p: float | None,
    target_price: float | None,
) -> tuple[float | None, bool | None]:
    """Calculate return_pct and target_hit."""
    if outcome_p is None or entry_p is None or entry_p <= 0:
        return None, None

    sign = 1 if action == "BUY" else (-1 if action == "SELL" else 0)
    if not sign:
        return None, None

    return_pct = round(sign * (outcome_p - entry_p) / entry_p * 100, 2)

    target_hit = None
    if target_price:
        target_hit = outcome_p >= target_price if action == "BUY" else outcome_p <= target_price

    return return_pct, target_hit


def evaluate_decision(
    user_id: str,
    decision_id: str,
    as_of: date | None = None,
) -> dict[str, Any] | None:
    """Kararın sonucunu ölçer: outcome_price, outcome_return_pct, target_hit (Prompt 13)."""
    dec = get_decision(decision_id)
    if not dec:
        return None

    # Verify ownership
    if dec.get("user") != user_id:
        raise PermissionError("Decision not owned by user")

    target_d = as_of or dec.get("target_date") or utc_today()
    sym = dec.get("asset_symbol", "")
    atype = _guess_asset_type(sym)

    outcome_p = _get_outcome_price(sym, atype, target_d)
    entry_p = _get_entry_price(sym, atype, dec)

    action = dec.get("action", "BUY").upper()
    return_pct, target_hit = _calculate_return_and_target(
        action, entry_p, outcome_p, dec.get("target_price")
    )

    update_fields: dict[str, Any] = {}
    if outcome_p is not None:
        update_fields["outcome_price"] = outcome_p
    if return_pct is not None:
        update_fields["outcome_return_pct"] = return_pct
    if target_hit is not None:
        update_fields["target_hit"] = target_hit

    if update_fields:
        try:
            updated = admin_update("decisions", decision_id, update_fields, user_id)
            dec.update(decision_to_dict(updated))
        except PermissionError:
            raise
        except Exception as exc:
            logger.error("Karar sonucu kaydedilemedi (%s): %s", decision_id, exc)

    return dec


def auto_close_expired_decisions(days_before: int = 0) -> list[dict]:
    """Hedef tarihleri dolmuş ama REVIEWED yapılmamış kararları EXPIRED yapar ve sonuçları doldurur."""
    cutoff = utc_today() - timedelta(days=days_before)
    closed: list[dict] = []
    failed_ids: list[str] = []

    # Admin client ile tüm OPEN kararları çek (user client listRule sadece kendi kararlarını görür)
    admin = get_admin_client()
    records = admin.collection("decisions").get_full_list(
        query_params={"filter": "status = 'OPEN'", "sort": "target_date"}
    )

    for record in records:
        target_date = record.target_date
        if target_date is None:
            continue
        # target_date is string "YYYY-MM-DD HH:MM:SS.mmmZ"
        try:
            target_d = date.fromisoformat(str(target_date).split(" ")[0])
        except Exception:
            continue
        if target_d >= cutoff:
            continue

        user_id = record.user
        dec_id = record.id

        # Her karar izole: biri patlasa da diğerleri işlenir (v8 P5)
        try:
            evaluate_decision(user_id, dec_id, as_of=target_d)
            admin_update("decisions", dec_id, {"status": "EXPIRED"}, user_id)
            updated = get_decision(dec_id)
            if updated:
                closed.append(updated)
        except Exception as exc:
            failed_ids.append(dec_id)
            logger.error("auto_close başarısız (%s): %s", dec_id, exc)

    if failed_ids:
        logger.error("auto_close: %d karar başarısız: %s", len(failed_ids), failed_ids)
    return closed


def _get_market_prices(
    symbol: str,
    atype: str,
    decision_date: date | None,
    target_date: date | None,
    price_fn: Callable[[str], float | None],
) -> tuple[float | None, float | None]:
    """Entry ve outcome fiyatlarını al."""
    from services.price_service import get_price_on

    entry_price = None
    if decision_date:
        entry_price = get_price_on(symbol, atype, decision_date)

    outcome_price = None
    if target_date:
        outcome_price = get_price_on(symbol, atype, target_date)
    if outcome_price is None:
        outcome_price = price_fn(symbol)

    return entry_price, outcome_price


def _validate_ai_config() -> None:
    """AI konfigürasyonunu doğrula."""
    if not config.OPENROUTER_API_KEY or not config.OPENROUTER_API_KEY.strip():
        raise AIUnavailableError("OpenRouter API anahtarı yapılandırılmadı")
    if not config.OPENROUTER_MODELS or not config.OPENROUTER_MODELS.strip():
        raise AIGenerationError("AI model listesi boş")


def _build_update_fields(retrospective: str, status: str) -> dict[str, Any]:
    """DB güncelleme alanlarını oluştur."""
    update_fields: dict[str, Any] = {"ai_retrospective": retrospective}
    if status in ("EXPIRED", "REVIEWED"):
        update_fields["status"] = "REVIEWED"
    return update_fields


def _build_response(decision_id: str, retrospective: str, status: str) -> dict:
    """Yanıt dict'ini oluştur."""
    return {
        "decision_id": decision_id,
        "retrospective": retrospective,
        "status": "REVIEWED" if status in ("EXPIRED", "REVIEWED") else status,
        "api_available": True,
    }


def generate_ai_retrospective(
    decision_id: str,
    price_fn: Callable[[str], float | None] | None = None,
    market_context: str | None = None,
) -> dict:
    """Bir karar için AI post-mortem (retrospektif) üretir.

    Sadece EXPIRED/REVIEWED kararlar için status REVIEWED yapar.
    OPEN kararlar için sadece ai_retrospective yazılır, status değiştirilmez.
    Entry price = karar tarihi fiyatı, outcome price = vade/güncel fiyat.
    """
    decision = get_decision(decision_id)
    if decision is None:
        raise AIUnavailableError("Karar bulunamadı")

    user_id = decision.get("user")
    if not user_id:
        raise ForbiddenError("Karar sahipliği belirlenemedi")

    if price_fn is None:
        mgr = AssetManager()
        price_fn = lambda sym: mgr.get_price(sym, _guess_asset_type(sym))

    symbol = decision.get("asset_symbol", "")
    atype = _guess_asset_type(symbol)
    decision_date = decision.get("decision_date")
    target_date = decision.get("target_date")
    status = decision.get("status", "OPEN")

    entry_price, outcome_price = _get_market_prices(
        symbol, atype, decision_date, target_date, price_fn
    )

    market_data = {}
    if entry_price is not None:
        market_data["price_on_decision"] = entry_price
    if outcome_price is not None:
        market_data["price_on_maturity"] = outcome_price

    _validate_ai_config()

    try:
        retrospective = generate_decision_retrospective(
            decision,
            market_data=market_data if market_data else None,
            api_key=config.OPENROUTER_API_KEY,
        )

        update_fields = _build_update_fields(retrospective, status)
        admin_update("decisions", decision_id, update_fields, user_id)

        return _build_response(decision_id, retrospective, status)

    except AIUnavailableError:
        raise
    except AIGenerationError:
        raise
    except Exception as exc:
        logger.error("Retrospektif oluşturulamadı (%s): %s", decision_id, exc)
        raise AIGenerationError("AI yanıt oluşturulamadı") from exc
