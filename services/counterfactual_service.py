"""
Counterfactual Service – Gölge Portföy ve 'Ne Olurdu?' Analizi
================================================================

Bu modül, kullanıcının bir karar verdiği anda portföy durumunu "dondurur" ve
sonradan "Ne olurdu?" (what-if) senaryoları çalıştırmak için gölge pozisyonlar
oluşturur, listeler ve karşılaştırır.

Temel Kavramlar:
- Shadow Position (Gölge Pozisyon): Bir karar anında portföydeki bir varlığın
  miktarını ve giriş fiyatını kaydeden, gelecekte karşılaştırma için kullanılan
  salt-okunur kayıt.
- HELD_INSTEAD: Karar "SELL" ise (varlık satıldı), gerçek portföyde nakit kaldığı
  için gölge portföyde varlığı "tutmuş gibi" sayar.
- BOUGHT_INSTEAD: Karar "BUY" ise (varlık alındı), gerçek portföyde varlık eklendiği
  için gölge portföyde "alınmamış gibi" sayar (nakit tutar).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from pocketbase.errors import ClientResponseError

from services.asset_types import guess_asset_type
from services.decision_service import get_decision
from services.errors import ForbiddenError
from services.pb import get_client
from services.price_service import get_price_on
from services.utils import utc_today

# --------------------------------------------------------------------
# 1. Yardımcı: Tek Varlık Fiyatı
# --------------------------------------------------------------------


def _get_price(
    symbol: str, asset_type: str, as_of: date, price_fn: Callable[[str], float | None] | None
) -> float | None:
    """Fiyat fonksiyonu veya price_service ile fiyat getir."""
    if price_fn:
        return price_fn(symbol)
    return get_price_on(symbol, asset_type, as_of)


# --------------------------------------------------------------------
# 2. Gölge Pozisyon Oluşturma
# --------------------------------------------------------------------


def create_shadow_position(
    user_id: str,
    decision_id: str,
    asset_symbol: str,
    shadow_type: str,
    quantity: float,
    entry_price: float,
    entry_date: date | None = None,
    exit_date: date | None = None,
    asset_type: str | None = None,
) -> dict[str, Any] | None:
    """Bir karar için gölge pozisyon oluşturur (sahiplik kontrolü ile)."""
    client = get_client()
    try:
        # Karar sahiplik kontrolü
        try:
            decision = client.collection("decisions").get_one(decision_id)
        except ClientResponseError as e:
            if e.status == 404:
                raise ForbiddenError("Decision does not belong to user") from e
            raise

        if getattr(decision, "user", None) != user_id:
            raise ForbiddenError("Decision does not belong to user")

        if asset_type is None:
            asset_type = guess_asset_type(asset_symbol)

        # Default entry_date to today if not provided
        if entry_date is None:
            entry_date = utc_today()

        body = {
            "user": user_id,
            "decision": decision_id,
            "asset_symbol": asset_symbol.upper(),
            "shadow_type": shadow_type.upper(),
            "quantity": quantity,
            "entry_price": entry_price,
            "asset_type": asset_type,
            "entry_date": entry_date.isoformat(),
        }
        if exit_date is not None:
            body["exit_date"] = exit_date.isoformat()

        record = client.collection("shadow_portfolios").create(body)
        return {
            "id": record.id,
            "user": getattr(record, "user", user_id),
            "decision": getattr(record, "decision", decision_id),
            "asset_symbol": getattr(record, "asset_symbol", asset_symbol.upper()),
            "shadow_type": getattr(record, "shadow_type", shadow_type.upper()),
            "quantity": getattr(record, "quantity", quantity),
            "entry_price": getattr(record, "entry_price", entry_price),
            "asset_type": getattr(record, "asset_type", asset_type),
            "created": getattr(record, "created", None),
        }
    except ForbiddenError:
        raise
    except Exception as exc:
        raise ValueError(f"Gölge pozisyon oluşturulamadı: {exc}") from exc


# --------------------------------------------------------------------
# 3. Gölge Pozisyon Listeleme
# --------------------------------------------------------------------


def get_shadow_positions(
    user_id: str | None = None,
    decision_id: str | None = None,
) -> list[dict[str, Any]]:
    """Gölge pozisyonları listeler (filtreli)."""
    client = get_client()
    from services.pb import pb_eq, pb_filter

    conditions: list[str] = []
    if user_id is not None:
        conditions.append(pb_eq("user", user_id))
    if decision_id is not None:
        conditions.append(pb_eq("decision", decision_id))

    filter_str = pb_filter(conditions) if conditions else ""
    query_params: dict[str, Any] = {"sort": "-created"}
    if filter_str:
        query_params["filter"] = filter_str

    records = client.collection("shadow_portfolios").get_full_list(query_params=query_params)
    return [
        {
            "id": r.id,
            "user": getattr(r, "user", None),
            "decision": getattr(r, "decision", None),
            "asset_symbol": getattr(r, "asset_symbol", ""),
            "shadow_type": getattr(r, "shadow_type", ""),
            "quantity": getattr(r, "quantity", 0.0),
            "entry_price": getattr(r, "entry_price", 0.0),
            "asset_type": getattr(r, "asset_type", "crypto"),
            "created": getattr(r, "created", None),
        }
        for r in records
    ]


# --------------------------------------------------------------------
# 4. Karşılaştırma Motoru: Gerçek vs Gölge
# --------------------------------------------------------------------


def compare_real_vs_shadow(
    as_of: date,
    real_holdings: list[dict[str, Any]],
    shadow_positions: list[dict[str, Any]] | None = None,
    price_fn: Callable[[str], float | None] | None = None,
) -> dict[str, Any]:
    """Gerçek portföy ile gölge pozisyonları kıyaslar ve fırsat maliyetini hesaplar."""
    if price_fn is None:
        price_fn = lambda sym: _get_price(sym, "crypto", as_of, None)

    if shadow_positions is None:
        shadow_positions = get_shadow_positions()

    # Convert shadow_positions to shadow_holdings format
    shadow_holdings: list[dict[str, Any]] = []
    for sp in shadow_positions:
        stype = sp.get("shadow_type", "")
        qty = sp.get("quantity", 0.0)
        sym = sp.get("asset_symbol", "")

        if stype == "HELD_INSTEAD":
            # Kararda satıldı, ama "tuttu sayılır": varlığı mevcut fiyatla değerle
            # entry_price sadece karar anındaki fiyat bilgisidir, değerlemede kullanılmaz
            shadow_holdings.append(
                {
                    "asset_symbol": sym,
                    "quantity": qty,
                    "type": sp.get("asset_type", "crypto"),
                }
            )
        else:
            shadow_holdings.append(
                {
                    "asset_symbol": sym,
                    "quantity": qty,
                    "type": sp.get("asset_type", "crypto"),
                }
            )

    def portfolio_value(holdings: list[dict[str, Any]]) -> float:
        total = 0.0
        for h in holdings:
            sym = h.get("asset_symbol", "")
            qty = h.get("quantity", 0.0)
            atype = h.get("type", "crypto")
            if sym and qty:
                p = _get_price(sym, atype, as_of, price_fn)
                if p is not None:
                    total += qty * p
        return total

    real_val = portfolio_value(real_holdings)
    shadow_val = portfolio_value(shadow_holdings)
    opp_cost = shadow_val - real_val
    opp_cost_pct = (opp_cost / real_val) if real_val != 0 else 0.0

    return {
        "as_of": as_of.isoformat(),
        "real_portfolio_value": round(real_val, 2),
        "shadow_portfolio_value": round(shadow_val, 2),
        "opportunity_cost": round(opp_cost, 2),
        "opportunity_cost_pct": round(opp_cost_pct, 6),
        "real_holdings": real_holdings,
        "shadow_holdings": shadow_holdings,
    }


# --------------------------------------------------------------------
# 5. What-If Senaryosu (Counterfactual)
# --------------------------------------------------------------------


def what_if_scenario(
    user_id: str,
    decision_id: str,
    as_of: date | None = None,
    price_fn: Callable[[str], float | None] | None = None,
) -> dict[str, Any]:
    """Bir karar için 'Ne olurdu?' senaryosu (sahiplik kontrolü)."""
    if as_of is None:
        as_of = utc_today()

    dec = get_decision(decision_id)
    if dec is None:
        return {"error": "decision not found"}

    # Sahiplik kontrolü
    if dec.get("user") != user_id:
        return {"error": "decision not found"}

    shadow_positions = get_shadow_positions(decision_id=decision_id)

    # Eğer karara bağlı gölge pozisyon varsa gerçek miktarlarını ve fiyatlarını kullan
    real_holdings: list[dict[str, Any]] = []
    if shadow_positions:
        for sp in shadow_positions:
            stype = sp.get("shadow_type", "")
            qty = sp.get("quantity", 0.0)
            entry_p = sp.get("entry_price", 0.0)
            sym = sp.get("asset_symbol", dec["asset_symbol"])

            if stype == "HELD_INSTEAD":
                # Kararda satıldı, elde nakit var: gerçek değer = nakit gelir
                real_holdings.append(
                    {
                        "asset_symbol": "USDT",
                        "quantity": qty * entry_p,
                        "type": "cash",
                    }
                )
            else:
                real_holdings.append(
                    {
                        "asset_symbol": sym,
                        "quantity": qty,
                        "type": sp.get("asset_type", "crypto"),
                    }
                )
    else:
        # Bağlı gölge pozisyon henüz yoksa karar sembolünden örnek pozisyon
        real_holdings.append(
            {
                "asset_symbol": dec["asset_symbol"],
                "quantity": 1.0,
                "type": guess_asset_type(dec["asset_symbol"]),
            }
        )

    comp = compare_real_vs_shadow(as_of, real_holdings, shadow_positions, price_fn)

    return {
        "decision_id": dec["id"],
        "decision": {
            "id": dec["id"],
            "date": dec["date"].isoformat() if dec.get("date") else None,
            "asset_symbol": dec["asset_symbol"],
            "action": dec["action"],
            "rationale": dec["rationale"],
            "sentiment": dec["sentiment"],
            "target_price": dec["target_price"],
            "target_date": dec["target_date"].isoformat() if dec.get("target_date") else None,
            "status": dec["status"],
        },
        "as_of": comp["as_of"],
        "real_portfolio_value": comp["real_portfolio_value"],
        "shadow_portfolio_value": comp["shadow_portfolio_value"],
        "opportunity_cost": comp["opportunity_cost"],
        "opportunity_cost_pct": comp["opportunity_cost_pct"],
        "real_holdings": comp["real_holdings"],
        "shadow_holdings": comp["shadow_holdings"],
    }


# --------------------------------------------------------------------
# 6. Gölge Pozisyon Silme
# --------------------------------------------------------------------


def delete_shadow_position(user_id: str, shadow_id: str) -> bool:
    """Gölge pozisyon siler (sahiplik kontrolü ile)."""
    client = get_client()
    try:
        record = client.collection("shadow_portfolios").get_one(shadow_id)
        if getattr(record, "user", None) != user_id:
            raise ForbiddenError("Shadow position does not belong to user")
        client.collection("shadow_portfolios").delete(shadow_id)
        return True
    except ForbiddenError:
        raise
    except Exception as e:
        from pocketbase.errors import ClientResponseError

        if isinstance(e, ClientResponseError) and e.status == 404:
            raise ValueError("Shadow position not found")
        raise ValueError("Shadow position not found")
