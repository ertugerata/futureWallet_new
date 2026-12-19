"""
FutureWallet – Event-Sourcing İşlem ve Snapshot Motoru (PocketBase)
====================================================================
Kullanıcının tüm alım, satım, temettü ve nakit akışı işlemlerini PocketBase
`transactions` koleksiyonunda saklar ve tarihsel portföy snapshot'larını
hesaplar.

Prompt 5, 7, 9 ile uyumlu hale getirilmiştir.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict, defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any, Literal, Optional

from services.asset_types import _guess_asset_type
from services.enums import TransactionType
from services.errors import ForbiddenError, InsufficientBalanceError, NotFoundError
from services.multi_asset_manager import AssetManager
from services.pb import (
    admin_create,
    admin_update,
    ensure_user_filter,
    get_admin_client,
    get_client,
    pb_compare,
    pb_eq,
    pb_filter,
)
from services.utils import utc_today

logger = logging.getLogger(__name__)


# Kullanıcı bazlı concurrency kilidi (LRU cache - P6: sınırlı boyut)
_MAX_USER_LOCKS = 1024
_user_locks: OrderedDict[str, threading.Lock] = OrderedDict()
_user_locks_lock = threading.Lock()


def _get_user_lock(user_id: str) -> threading.Lock:
    """Kullanıcı kilidini al (LRU eviction)."""
    with _user_locks_lock:
        if user_id in _user_locks:
            # Move to end (most recently used)
            _user_locks.move_to_end(user_id)
            return _user_locks[user_id]

        if len(_user_locks) >= _MAX_USER_LOCKS:
            # Evict least recently used
            _user_locks.popitem(last=False)

        lock = threading.Lock()
        _user_locks[user_id] = lock
        return lock


# ---------------------------------------------------------------------------
# Tip tanımları
# ---------------------------------------------------------------------------

AssetHolding = dict  # {'asset_symbol': str, 'quantity': float, 'type': str, 'average_cost': float}
PortfolioSnapshot = dict  # {'as_of': str, 'holdings': List[Dict], 'total_value': float, 'total_cost': float, 'pnl': float, 'pnl_pct': float}
TimeTravelResult = dict  # {'t_start': str, 't_target': str, 'holdings': List[Dict], 'value_at_start': float, 'value_at_target': float, 'pnl': float, 'pnl_pct': float}


def _tx_get(tx: Any, key: str, default: Any = None) -> Any:
    """PB Record veya dict nesnesinden alan okur."""
    if isinstance(tx, dict):
        return tx.get(key, default)
    return getattr(tx, key, default)


def _build_holdings_from_transactions(
    transactions: list[Any],
) -> tuple[dict[str, AssetHolding], float, float]:
    """PB transactions kayıtları → (net pozisyonlar, realized_proceeds, realized_pnl).

    Returns:
        holdings: sembol -> AssetHolding dict
        realized_proceeds: toplam satış hasılatı (nett fee)
        realized_pnl: toplam gerçekleşmiş kar/zarar
    """
    holdings: dict[str, AssetHolding] = {}
    realized_proceeds = 0.0
    realized_pnl = 0.0

    for tx in transactions:
        if _tx_get(tx, "voided", False):
            continue

        sym = str(_tx_get(tx, "asset_symbol", "")).upper()
        tx_type = str(_tx_get(tx, "type", "BUY")).upper()
        quantity = float(_tx_get(tx, "quantity", 0) or 0)
        price = float(_tx_get(tx, "price", 0) or 0)
        fee = float(_tx_get(tx, "fee", 0) or 0)

        if tx_type == "BUY":
            if sym not in holdings:
                holdings[sym] = {
                    "asset_symbol": sym,
                    "quantity": 0.0,
                    "type": _guess_asset_type(sym),
                    "average_cost": 0.0,
                    "total_cost": 0.0,
                }
            h = holdings[sym]
            cost_basis = quantity * price + fee
            h["total_cost"] += cost_basis
            h["quantity"] += quantity
            if h["quantity"] > 0:
                h["average_cost"] = h["total_cost"] / h["quantity"]
            # BUY nakit akışı: CASH kovasından düş (maliyet + komisyon)
            cash = holdings.setdefault(
                "CASH",
                {
                    "asset_symbol": "CASH",
                    "quantity": 0.0,
                    "type": "cash",
                    "total_cost": 0.0,
                    "average_cost": 0.0,
                },
            )
            cash["quantity"] -= cost_basis

        elif tx_type == "SELL":
            if sym in holdings:
                h = holdings[sym]
                avg_cost = h["average_cost"]
                # Pozisyonu azalt
                h["quantity"] = max(0.0, h["quantity"] - quantity)
                h["total_cost"] = h["quantity"] * avg_cost
                # SELL nakit akışı: CASH kovasına ekle (hasılat - komisyon)
                proceeds = quantity * price - fee
                cash = holdings.setdefault(
                    "CASH",
                    {
                        "asset_symbol": "CASH",
                        "quantity": 0.0,
                        "type": "cash",
                        "total_cost": 0.0,
                        "average_cost": 0.0,
                    },
                )
                cash["quantity"] += proceeds
                # Gerçekleşmiş K/Z hesapla
                realized_proceeds += proceeds
                realized_cost = quantity * avg_cost
                realized_pnl += proceeds - realized_cost

        elif tx_type in ("DIVIDEND", "CASH_IN"):
            # Nakit girişleri tek CASH kovasında toplanır
            cash = holdings.setdefault(
                "CASH",
                {
                    "asset_symbol": "CASH",
                    "quantity": 0.0,
                    "type": "cash",
                    "total_cost": 0.0,
                    "average_cost": 0.0,
                },
            )
            cash["quantity"] += quantity

        elif tx_type == "CASH_OUT":
            cash = holdings.setdefault(
                "CASH",
                {
                    "asset_symbol": "CASH",
                    "quantity": 0.0,
                    "type": "cash",
                    "total_cost": 0.0,
                    "average_cost": 0.0,
                },
            )
            cash["quantity"] = max(0.0, cash["quantity"] - quantity)

    return holdings, realized_proceeds, realized_pnl


def _get_holdings_at_date(user_id: str, as_of: date) -> dict[str, AssetHolding]:
    """Belirtilen tarihteki holdings'leri PB transactions collection'undan hesapla.

    Sadece as_of tarihi ve öncesindeki işlemleri dahil eder.
    PB timestamp formatı: YYYY-MM-DD 00:00:00.000Z (gün başı).
    as_of gününü dahil etmek için < (as_of + 1 gün) 00:00:00.000Z kullanılır (exclusive upper bound).
    """
    # as_of günü sonunu kapsayan exclusive upper bound
    as_of_end = as_of + timedelta(days=1)
    as_of_str = as_of_end.isoformat() + " 00:00:00.000Z"

    client = get_client()
    transactions = client.collection("transactions")
    filter_expr = ensure_user_filter(
        pb_filter(
            [
                pb_compare("timestamp", "<", as_of_str),  # exclusive upper bound
                pb_eq("voided", False),
            ]
        ),
        user_id,
    )

    try:
        records = transactions.get_full_list(
            query_params={"filter": filter_expr, "sort": "timestamp"}
        )
    except Exception as exc:
        logger.warning("Transactions okunurken hata (filtre: %s): %s", filter_expr, exc)
        # Fallback: tüm işlemleri çek, Python'da filtrele
        records = transactions.get_full_list(
            query_params={
                "filter": ensure_user_filter(pb_eq("voided", False), user_id),
                "sort": "timestamp",
            }
        )
        # Python tarafında kesin tarih filtresi
        filtered = []
        for r in records:
            ts_str = str(getattr(r, "timestamp", ""))
            try:
                ts_date = date.fromisoformat(
                    ts_str.split("T", maxsplit=1)[0].split(" ", maxsplit=1)[0]
                )
                if ts_date <= as_of:
                    filtered.append(r)
            except Exception:
                pass
        records = filtered

    holdings, _, _ = _build_holdings_from_transactions(records)
    return holdings


# ---------------------------------------------------------------------------
# 1. get_portfolio_snapshot
# ---------------------------------------------------------------------------


def get_portfolio_snapshot(
    user_id: str,
    as_of: date | None = None,
    price_fn: Callable[[str, str, Literal["USD", "TRY"]], float | None] | None = None,
    base_currency: Literal["USD", "TRY"] = "USD",
) -> PortfolioSnapshot:
    """Kullanıcının portföy snapshot'ı."""
    if as_of is None:
        as_of = utc_today()

    holdings = _get_holdings_at_date(user_id, as_of)

    if price_fn is None:
        mgr = AssetManager()
        price_fn = lambda sym, atype, _dt: mgr.get_price(sym, atype, base_currency)
    from typing import no_type_check

    # Wrap price_fn to always accept 3 args (sym, atype, date)
    @no_type_check
    def _normalize_price_fn(
        fn: Callable[[str, str], float | None]
        | Callable[[str, str, date], float | None]
        | Callable[[str, str, Literal["USD", "TRY"]], float | None]
        | None,
    ) -> Callable[[str, str, date | Literal["USD", "TRY"]], float | None] | None:
        import inspect

        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        if len(params) == 2:
            # 2-arg function (sym, atype) -> wrap to add date (unused for default mgr)
            return lambda sym, atype, dt: fn(sym, atype)
        return fn

    price_fn = _normalize_price_fn(price_fn)

    # cash_received yalnız DIVIDEND girişlerinin toplamıdır; CASH_IN nakit kovasına girer ama
    # temettü sayılmaz (review #4/#5)
    client = get_client()
    as_of_end = as_of + timedelta(days=1)
    as_of_str = as_of_end.isoformat() + " 00:00:00.000Z"
    div_filter = ensure_user_filter(
        pb_filter(
            [
                pb_eq("type", "DIVIDEND"),
                pb_eq("voided", False),
                pb_compare("timestamp", "<", as_of_str),
            ]
        ),
        user_id,
    )
    dividend_records = client.collection("transactions").get_full_list(
        query_params={"filter": div_filter}
    )
    cash_received = float(sum(_tx_get(r, "quantity", 0) or 0 for r in dividend_records))

    # Gerçekleşmiş K/Z hesapla (as_of'e kadar olan işlemler için)
    tx_filter = ensure_user_filter(
        pb_filter(
            [
                pb_eq("voided", False),
                pb_compare("timestamp", "<", as_of_str),
            ]
        ),
        user_id,
    )
    tx_records = client.collection("transactions").get_full_list(
        query_params={"filter": tx_filter, "sort": "timestamp"}
    )
    _, realized_proceeds, realized_pnl = _build_holdings_from_transactions(tx_records)

    # price_fn adapter: pass date through (already normalized to 3-arg sym, atype, date)
    def price_fn_3arg(sym: str, atype: str, dt: date) -> Optional[float]:
        return price_fn(sym, atype, dt)  # type: ignore[arg-type]

    return _snapshot_from_holdings(
        holdings=holdings,
        cash_received=cash_received,
        as_of=as_of,
        price_fn=price_fn_3arg,
        realized_proceeds=realized_proceeds,
        realized_pnl=realized_pnl,
    )


# ---------------------------------------------------------------------------
# 2. time_travel_portfolio
# ---------------------------------------------------------------------------


def time_travel_portfolio(
    user_id: str,
    t_start: date,
    t_target: date,
    price_fn: Callable[[str, str, date], float | None]
    | Callable[[str, str, date, Literal["USD", "TRY"]], float | None]
    | None = None,
    base_currency: Literal["USD", "TRY"] = "USD",
) -> TimeTravelResult:
    """T_start pozisyonlarını T_target fiyatlarıyla değerler."""
    start_holdings = _get_holdings_at_date(user_id, t_start)

    if price_fn is None:
        from services.price_service import get_price_on

        price_fn = lambda sym, atype, dt: get_price_on(
            sym, atype, dt, target_currency=base_currency
        )

    def _call_price_fn(sym: str, atype: str, dt: date) -> Optional[float]:
        # Handle both 3-arg (sym, atype, dt) and 4-arg (sym, atype, dt, currency) functions
        try:
            argcount = price_fn.__code__.co_argcount
            if argcount == 4:
                return price_fn(sym, atype, dt, base_currency)  # type: ignore[call-arg]
        except Exception:
            pass
        return price_fn(sym, atype, dt)  # type: ignore[call-arg]

    value_at_start = 0.0
    value_at_target = 0.0
    result_holdings: list[dict[str, Any]] = []

    for sym, h in start_holdings.items():
        qty = h["quantity"]
        if qty <= 0:
            continue
        atype = h.get("type", _guess_asset_type(sym))
        price_start = _call_price_fn(sym, atype, t_start)
        price_target = _call_price_fn(sym, atype, t_target)
        if price_start is not None:
            value_at_start += qty * price_start
        if price_target is not None:
            value_at_target += qty * price_target

    pnl = value_at_target - value_at_start
    pnl_pct = (pnl / value_at_start * 100.0) if value_at_start > 0 else 0.0

    return {
        "t_start": t_start.isoformat(),
        "t_target": t_target.isoformat(),
        "holdings": result_holdings,
        "value_at_start": value_at_start,
        "value_at_target": value_at_target,
        "pnl": pnl,
        "pnl_pct": pnl_pct,
    }


# ---------------------------------------------------------------------------
# 3. add_transaction (Yetersiz bakiye & Stok kilit kontrolü, Prompt 7)
# ---------------------------------------------------------------------------


def add_transaction(
    user_id: str,
    asset_symbol: str,
    tx_type: str,
    quantity: float,
    price: float,
    fee: float = 0.0,
    timestamp: date | None = None,
) -> dict:
    """Yeni bir işlem kaydı ekler (event log). SELL işleminde stok kontrolü yapar."""
    if timestamp is None:
        timestamp = utc_today()

    tx_type_upper = tx_type.upper()
    allowed = {t.value for t in TransactionType}
    if tx_type_upper not in allowed:
        raise ValueError(f"tx_type: {tx_type!r} — allowed: {allowed}")

    asset_symbol_upper = asset_symbol.upper()

    with _get_user_lock(user_id):
        if tx_type_upper in ("SELL", "CASH_OUT"):
            current_holdings = _get_holdings_at_date(user_id, timestamp)
            if tx_type_upper == "SELL":
                current_qty = current_holdings.get(asset_symbol_upper, {}).get("quantity", 0.0)
                if quantity > current_qty:
                    raise InsufficientBalanceError(
                        f"Yetersiz stok: {asset_symbol_upper} eldeki miktar={current_qty}, satılmak istenen={quantity}"
                    )
            else:
                balance = current_holdings.get("CASH", {}).get("quantity", 0.0)
                if quantity > balance:
                    raise InsufficientBalanceError(
                        f"Yetersiz bakiye: nakit={balance}, çekilmek istenen={quantity}"
                    )

        # Timeline validation for retroactive transactions (SELL/CASH_OUT)
        # If transaction date is in the past, verify it doesn't cause negative stock/cash
        # on any subsequent date
        today = utc_today()
        if timestamp < today and tx_type_upper in ("SELL", "CASH_OUT"):
            _validate_timeline(
                user_id, timestamp, asset_symbol_upper, tx_type_upper, quantity, price, fee
            )

        # ISO format tarih
        ts_str = f"{timestamp.isoformat()} 00:00:00.000Z"

        data = {
            "asset_symbol": asset_symbol_upper,
            "type": tx_type_upper,
            "quantity": quantity,
            "price": price,
            "fee": fee,
            "timestamp": ts_str,
            "voided": False,
        }

        record = admin_create("transactions", data, user_id)

        return {
            "id": record.id,
            "user": user_id,
            "asset_symbol": asset_symbol_upper,
            "type": tx_type_upper,
            "quantity": quantity,
            "price": price,
            "fee": fee,
            "timestamp": ts_str,
            "voided": False,
        }


def _apply_for_timeline(holdings: dict[str, AssetHolding], tx: Any) -> None:
    """Zaman çizelgesi doğrulaması için İŞLEM aritmetiği (clamp'siz, nakit akışlı).

    _apply_transaction'ın görüntü versiyonundan farkı: negatif pozisyon/nakite
    izin verir — böylece retroaktif aşırı satış ve nakit açığı tespit edilir
    (v8 P4-b/P8).
    """
    if _tx_get(tx, "voided", False):
        return

    sym = str(_tx_get(tx, "asset_symbol", "")).upper()
    tx_type = str(_tx_get(tx, "type", "BUY")).upper()
    quantity = float(_tx_get(tx, "quantity", 0) or 0)
    price = float(_tx_get(tx, "price", 0) or 0)
    fee = float(_tx_get(tx, "fee", 0) or 0)

    def _cash() -> AssetHolding:
        return holdings.setdefault(
            "CASH",
            {
                "asset_symbol": "CASH",
                "quantity": 0.0,
                "type": "cash",
                "total_cost": 0.0,
                "average_cost": 0.0,
            },
        )

    def _pos() -> AssetHolding:
        if sym not in holdings:
            holdings[sym] = {
                "asset_symbol": sym,
                "quantity": 0.0,
                "type": _guess_asset_type(sym),
                "average_cost": 0.0,
                "total_cost": 0.0,
            }
        return holdings[sym]

    if tx_type == "BUY":
        h = _pos()
        cost_basis = quantity * price + fee
        h["quantity"] += quantity
        h["total_cost"] += cost_basis
        if h["quantity"] > 0:
            h["average_cost"] = h["total_cost"] / h["quantity"]
        _cash()["quantity"] -= cost_basis
    elif tx_type == "SELL":
        h = _pos()
        h["quantity"] -= quantity
        h["total_cost"] = max(0.0, h["quantity"]) * h["average_cost"]
        _cash()["quantity"] += quantity * price - fee
    elif tx_type in ("DIVIDEND", "CASH_IN"):
        _cash()["quantity"] += quantity
    elif tx_type == "CASH_OUT":
        _cash()["quantity"] -= quantity


def _timeline_states(tx_seq: list) -> dict[tuple[str, str], float]:
    """İşlem dizisini replay et; her işlemden sonra (tarih, sembol) → miktar haritası.

    Aynı (tarih, sembol) tekrar gelirse EN KÜÇÜK (dip) değer korunur.
    """
    holdings: dict[str, AssetHolding] = {}
    low: dict[tuple[str, str], float] = {}
    for tx in tx_seq:
        _apply_for_timeline(holdings, tx)
        day = str(_tx_get(tx, "timestamp", ""))[:10]
        for sym, h in holdings.items():
            key = (day, sym)
            q = h["quantity"]
            if key not in low or q < low[key]:
                low[key] = q
    return low


def _check_timeline_regression(before_txs: list, after_txs: list, err_prefix: str) -> None:
    """after'da, before'a kıyasla İLK DEFA negatif olan (tarih, sembol) varsa 409.

    Önceden var olan negatif durum (ör. bütçesiz BUY'ın yarattığı açık) yeni
    işlemin suçu değildir; sadece bu işlemle/bu void'le BOZULAN günler reddedilir
    (v8 P4-2/P8).
    """
    before = _timeline_states(before_txs)
    after = _timeline_states(after_txs)
    eps = -1e-9
    for (day, sym), qty in after.items():
        if qty < eps and before.get((day, sym), 0.0) >= eps:
            raise InsufficientBalanceError(
                f"{err_prefix}: {sym} {day} tarihinde negatif ({qty:.6f})"
            )


def _open_txs(user_id: str) -> list:
    client = get_client()
    filter_expr = ensure_user_filter(pb_eq("voided", False), user_id)
    return list(
        client.collection("transactions").get_full_list(
            query_params={"filter": filter_expr, "sort": "timestamp"}
        )
    )


def _validate_timeline(
    user_id: str,
    tx_date: date,
    asset_symbol: str,
    tx_type: str,
    quantity: float,
    price: float,
    fee: float,
) -> None:
    """Retroaktif SELL/CASH_OUT sonrası zaman çizelgesi bozuluyorsa 409.

    Raises:
        InsufficientBalanceError: yeni işlem herhangi bir tarihte ilk defa
            negatif stok/nakit yaratıyorsa
    """
    simulated_tx = {
        "asset_symbol": asset_symbol,
        "type": tx_type,
        "quantity": quantity,
        "price": price,
        "fee": fee,
        "timestamp": f"{tx_date.isoformat()} 00:00:00.000Z",
        "voided": False,
    }
    open_txs = _open_txs(user_id)
    before = sorted(open_txs, key=lambda x: str(_tx_get(x, "timestamp", "")))
    after = sorted([*open_txs, simulated_tx], key=lambda x: str(_tx_get(x, "timestamp", "")))
    _check_timeline_regression(before, after, "Zaman çizelgesi ihlali")


# ---------------------------------------------------------------------------
# 4. get_transactions
# ---------------------------------------------------------------------------


def get_transactions(
    user_id: str,
    asset_symbol: str | None = None,
    tx_type: str | None = None,
    limit: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    """Kullanıcının işlem listesi (filtrelenmiş)."""
    client = get_client()
    transactions = client.collection("transactions")

    conditions = [pb_eq("user", user_id)]
    if asset_symbol is not None:
        conditions.append(pb_eq("asset_symbol", asset_symbol.upper()))
    if tx_type is not None:
        conditions.append(pb_eq("type", tx_type.upper()))
    if start_date is not None:
        conditions.append(pb_compare("timestamp", ">=", start_date))
    if end_date is not None:
        conditions.append(pb_compare("timestamp", "<=", end_date))

    filter_str = pb_filter(conditions)
    query_params: dict[str, Any] = {"filter": filter_str, "sort": "-timestamp"}

    if limit is not None:
        records = transactions.get_list(page=1, per_page=limit, query_params=query_params).items
    else:
        records = transactions.get_full_list(query_params=query_params)

    return [
        {
            "id": r.id,
            "user": getattr(r, "user", user_id),
            "asset_symbol": getattr(r, "asset_symbol", ""),
            "type": getattr(r, "type", ""),
            "quantity": getattr(r, "quantity", 0),
            "price": getattr(r, "price", 0),
            "fee": getattr(r, "fee", 0),
            "timestamp": getattr(r, "timestamp", ""),
            "voided": getattr(r, "voided", False),
        }
        for r in records
    ]


# ---------------------------------------------------------------------------
# 5. void_transaction
# ---------------------------------------------------------------------------


def void_transaction(
    user_id: str,
    transaction_id: str,
) -> dict:
    """İşlem kaydını voided yap (soft delete).

    - Zaten void edilmiş işlem tekrar void -> 409 (idempotent değil, hata dön)
    - Void sonrası negatif stok/nakit oluşuyorsa 409
    """
    with _get_user_lock(user_id):
        # Önce işlemi oku - var mı, zaten void mu?
        client = get_client()
        try:
            record = client.collection("transactions").get_one(transaction_id)
        except Exception as e:
            from pocketbase.errors import ClientResponseError

            if isinstance(e, ClientResponseError) and e.status == 404:
                raise NotFoundError(f"İşlem bulunamadı: {transaction_id}") from e
            raise

        # Sahiplik kontrolü
        if getattr(record, "user", None) != user_id:
            raise ForbiddenError("Bu işlemi iptal etme yetkiniz yok")

        # Zaten void edilmiş mi?
        if getattr(record, "voided", False):
            raise InsufficientBalanceError(f"İşlem zaten iptal edilmiş: {transaction_id}")

        # Void et
        try:
            admin_update("transactions", transaction_id, {"voided": True}, user_id)
        except Exception as e:
            from pocketbase.errors import ClientResponseError

            if isinstance(e, ClientResponseError):
                if e.status == 404:
                    raise NotFoundError(f"İşlem bulunamadı: {transaction_id}") from e
                if e.status == 403:
                    raise ForbiddenError("Bu işlemi iptal etme yetkiniz yok") from e
            raise

        # Cascade validation: void sonrası TÜM tarihler için stok/nakit >= 0 kontrol et
        _validate_post_void_timeline(user_id, transaction_id)

        return {"status": "voided", "transaction_id": transaction_id}


def _validate_post_void_timeline(user_id: str, voided_tx_id: str) -> None:
    """Void'lanan işlem düşüldüğünde zaman çizelgesi bozuluyorsa 409 (v8 P8).

    Raises:
        InsufficientBalanceError: void sonrası herhangi bir tarihte İLK DEFA
            negatif stok/nakit oluşuyorsa
    """

    # Çağrı void YAZIMINDAN SONRA gelir: DB'de tx artık voided=true. "before"
    # durumu (tx henüz ayaktı) için kaydı replay'e geri ekleriz.
    def _ts(x: object) -> str:
        return str(_tx_get(x, "timestamp", ""))

    after = _open_txs(user_id)
    try:
        # void'lanmış kayıt kullanıcı kurallarında görünmeyebilir → admin okuması
        revived = get_admin_client().collection("transactions").get_one(voided_tx_id)
    except Exception:
        revived = None
    if revived is not None and getattr(revived, "voided", False):
        # void'lanmamış gibi replay et (yoksa _apply_for_timeline onu atlar)
        replay = {
            "id": getattr(revived, "id", ""),
            "asset_symbol": getattr(revived, "asset_symbol", ""),
            "type": getattr(revived, "type", ""),
            "quantity": getattr(revived, "quantity", 0),
            "price": getattr(revived, "price", 0),
            "fee": getattr(revived, "fee", 0) or 0,
            "timestamp": str(getattr(revived, "timestamp", "")),
            "voided": False,
        }
        before = sorted([*after, replay], key=_ts)
    else:
        before = sorted(after, key=_ts)
    _check_timeline_regression(before, sorted(after, key=_ts), "Void sonrası ihlal")


# ---------------------------------------------------------------------------
# 6. get_portfolio_snapshots (bulk - P5: N+1 elimination)
# ---------------------------------------------------------------------------


def _snapshot_from_holdings(
    holdings: dict[str, AssetHolding],
    cash_received: float,
    as_of: date,
    price_fn: Callable[[str, str, date], Optional[float]],
    missing_prices: list[str] | None = None,
    base_currency: str = "USD",
    realized_proceeds: float = 0.0,
    realized_pnl: float = 0.0,
) -> PortfolioSnapshot:
    """Holdings dict'inden PortfolioSnapshot üretir (tekil ve toplu için ortak)."""
    total_value = 0.0
    total_cost = 0.0
    holdings_list = []

    for sym, h in holdings.items():
        qty = h["quantity"]
        if qty <= 0:
            continue
        atype = h.get("type", _guess_asset_type(sym))
        if atype == "cash":
            current_price: float = 1.0
        else:
            price_val = price_fn(sym, atype, as_of)
            if price_val is None:
                current_price = 0.0
                if missing_prices is not None:
                    missing_prices.append(f"{sym}@{as_of.isoformat()}")
            else:
                current_price = price_val
        val = qty * current_price
        cost = h.get("total_cost", 0.0)
        unrealized_pnl = val - cost
        unrealized_pnl_pct = (unrealized_pnl / cost * 100.0) if cost > 0 else 0.0

        total_value += val
        total_cost += cost
        holdings_list.append(
            {
                "asset_symbol": sym,
                "quantity": qty,
                "current_price": current_price,
                "current_value": val,
                "average_cost": h.get("average_cost", 0.0),
                "total_cost": cost,
                "unrealized_pnl": unrealized_pnl,
                "unrealized_pnl_pct": unrealized_pnl_pct,
                "type": atype,
            }
        )

    pnl = total_value - total_cost
    pnl_pct = (pnl / total_cost * 100.0) if total_cost > 0 else 0.0

    return {
        "as_of": as_of.isoformat(),
        "holdings": holdings_list,
        "total_value": total_value,
        "total_cost": total_cost,
        "cash_received": cash_received,
        "realized_proceeds": realized_proceeds,
        "realized_pnl": realized_pnl,
        "pnl": pnl,
        "pnl_pct": pnl_pct,
    }


def _fetch_transactions_and_dividends(
    admin: Any,
    user_id: str,
    end_date: date,
) -> tuple[dict[date, list[Any]], dict[date, float]]:
    """İşlem ve temettü kayıtlarını çekip tarihe göre gruplar."""
    end_str = (end_date + timedelta(days=1)).isoformat() + " 00:00:00.000Z"
    filter_expr = ensure_user_filter(
        pb_filter(
            [
                pb_eq("voided", False),
                pb_compare("timestamp", "<", end_str),
            ]
        ),
        user_id,
    )
    records = admin.collection("transactions").get_full_list(
        query_params={"filter": filter_expr, "sort": "timestamp"}
    )

    txs_by_date: dict[date, list[Any]] = defaultdict(list)
    for r in records:
        ts_str = str(getattr(r, "timestamp", ""))
        try:
            ts_date = date.fromisoformat(ts_str.split("T", maxsplit=1)[0].split(" ", maxsplit=1)[0])
            txs_by_date[ts_date].append(r)
        except Exception:
            pass

    div_filter = ensure_user_filter(
        pb_filter(
            [
                pb_eq("type", "DIVIDEND"),
                pb_eq("voided", False),
                pb_compare("timestamp", "<", end_str),
            ]
        ),
        user_id,
    )
    div_records = admin.collection("transactions").get_full_list(
        query_params={"filter": div_filter}
    )
    div_by_date: dict[date, list[Any]] = defaultdict(list)
    for r in div_records:
        ts_str = str(getattr(r, "timestamp", ""))
        try:
            ts_date = date.fromisoformat(ts_str.split("T", maxsplit=1)[0].split(" ", maxsplit=1)[0])
            div_by_date[ts_date].append(r)
        except Exception:
            pass

    cash_received_by_date: dict[date, float] = {}
    for d, divs in div_by_date.items():
        cash_received_by_date[d] = float(sum(_tx_get(r, "quantity", 0) or 0 for r in divs))

    return txs_by_date, cash_received_by_date


def _build_price_fn(
    records: list[Any],
    dates: list[date],
    custom_price_fn: Callable[[str, str, date], Optional[float]] | None,
) -> Callable[[str, str, date], Optional[float]]:
    """Fiyat fonksiyonu oluştur (custom verildiyse kullan, yoksa bulk cache + get_price_on)."""
    if custom_price_fn is not None:
        return custom_price_fn

    from services.asset_types import _guess_asset_type
    from services.price_service import get_price_on as _get_price_on
    from services.price_service import get_prices_bulk

    all_symbols: set[str] = set()
    temp_holdings, _, _ = _build_holdings_from_transactions(records)
    for sym, h in temp_holdings.items():
        if h.get("type") != "cash":
            all_symbols.add(sym)

    asset_types = {
        s: h.get("type", _guess_asset_type(s))
        for s, h in temp_holdings.items()
        if h.get("type") != "cash"
    }
    if all_symbols:
        bulk_prices = get_prices_bulk(
            symbols=sorted(all_symbols),
            asset_types=asset_types,
            start_date=dates[0],
            end_date=dates[-1],
        )
    else:
        bulk_prices = {}

    def price_fn(sym: str, atype: str, on_date: date) -> Optional[float]:
        if sym in bulk_prices and on_date in bulk_prices[sym]:
            return bulk_prices[sym][on_date]
        return _get_price_on(sym, atype, on_date)

    return price_fn


def _compute_snapshots_incremental(
    dates: list[date],
    txs_by_date: dict[date, list[Any]],
    cash_received_by_date: dict[date, float],
    price_fn: Callable[[str, str, date], Optional[float]],
    base_currency: str = "USD",
) -> dict[date, PortfolioSnapshot]:
    """İşlemleri tarihe göre incremental uygulayıp snapshot üretir."""
    results: dict[date, PortfolioSnapshot] = {}
    current_holdings: dict[str, AssetHolding] = {}
    missing_prices: list[str] = []
    cum_realized_proceeds = 0.0
    cum_realized_pnl = 0.0

    tx_dates_sorted = sorted(txs_by_date.keys())
    tx_idx = 0

    for target_date in dates:
        while tx_idx < len(tx_dates_sorted) and tx_dates_sorted[tx_idx] <= target_date:
            tx_date = tx_dates_sorted[tx_idx]
            for tx in txs_by_date[tx_date]:
                _apply_transaction(current_holdings, tx)
                # Gerçekleşmiş K/Z'yi SELL işlemlerinde biriktir
                sym = str(_tx_get(tx, "asset_symbol", "")).upper()
                tx_type = str(_tx_get(tx, "type", "")).upper()
                if tx_type == "SELL":
                    quantity = float(_tx_get(tx, "quantity", 0) or 0)
                    price = float(_tx_get(tx, "price", 0) or 0)
                    fee = float(_tx_get(tx, "fee", 0) or 0)
                    if sym in current_holdings:
                        avg_cost = current_holdings[sym].get("average_cost", 0.0)
                        proceeds = quantity * price - fee
                        realized_cost = quantity * avg_cost
                        cum_realized_proceeds += proceeds
                        cum_realized_pnl += proceeds - realized_cost
            tx_idx += 1

        cum_cash = sum(cash_received_by_date[d] for d in cash_received_by_date if d <= target_date)

        holdings_copy = {}
        for sym, h in current_holdings.items():
            if h["quantity"] > 0:
                holdings_copy[sym] = h.copy()

        results[target_date] = _snapshot_from_holdings(
            holdings=holdings_copy,
            cash_received=cum_cash,
            as_of=target_date,
            price_fn=price_fn,
            missing_prices=missing_prices,
            base_currency=base_currency,
            realized_proceeds=cum_realized_proceeds,
            realized_pnl=cum_realized_pnl,
        )

    return results


def get_portfolio_snapshots(
    user_id: str,
    dates: list[date],
    base_currency: str = "USD",
    custom_price_fn: Callable[[str, str, date], Optional[float]] | None = None,
) -> dict[date, PortfolioSnapshot]:
    """
    Birden fazla tarih için portföy snapshot'larını toplu hesaplar (N+1 elimination).
    Tek geçiş: işlemler tarihe göre sıralı, imleçle her tarih için yalnızca o tarihe kadar
    olanları BİR KEZ uygular. Lookahead/çift sayım yok.
    """
    if not dates:
        return {}

    dates = sorted(dates)
    end_date = dates[-1]

    from services.pb import get_admin_client

    admin = get_admin_client()

    txs_by_date, cash_received_by_date = _fetch_transactions_and_dividends(admin, user_id, end_date)

    all_records = []
    for txs in txs_by_date.values():
        all_records.extend(txs)
    price_fn = _build_price_fn(all_records, dates, custom_price_fn)

    return _compute_snapshots_incremental(
        dates, txs_by_date, cash_received_by_date, price_fn, base_currency
    )


def _apply_transaction(holdings: dict[str, AssetHolding], tx: Any) -> None:
    """Tek bir işlemi holdings'a uygula."""
    if _tx_get(tx, "voided", False):
        return

    sym = str(_tx_get(tx, "asset_symbol", "")).upper()
    tx_type = str(_tx_get(tx, "type", "BUY")).upper()
    quantity = float(_tx_get(tx, "quantity", 0) or 0)
    price = float(_tx_get(tx, "price", 0) or 0)
    fee = float(_tx_get(tx, "fee", 0) or 0)

    if tx_type == "BUY":
        if sym not in holdings:
            holdings[sym] = {
                "asset_symbol": sym,
                "quantity": 0.0,
                "type": _guess_asset_type(sym),
                "average_cost": 0.0,
                "total_cost": 0.0,
            }
        h = holdings[sym]
        cost_basis = quantity * price + fee
        h["total_cost"] += cost_basis
        h["quantity"] += quantity
        if h["quantity"] > 0:
            h["average_cost"] = h["total_cost"] / h["quantity"]

    elif tx_type == "SELL":
        if sym in holdings:
            holdings[sym]["quantity"] = max(0.0, holdings[sym]["quantity"] - quantity)
            holdings[sym]["total_cost"] = holdings[sym]["quantity"] * holdings[sym]["average_cost"]

    elif tx_type in ("DIVIDEND", "CASH_IN"):
        cash = holdings.setdefault(
            "CASH",
            {
                "asset_symbol": "CASH",
                "quantity": 0.0,
                "type": "cash",
                "total_cost": 0.0,
                "average_cost": 0.0,
            },
        )
        cash["quantity"] += quantity

    elif tx_type == "CASH_OUT":
        cash = holdings.setdefault(
            "CASH",
            {
                "asset_symbol": "CASH",
                "quantity": 0.0,
                "type": "cash",
                "total_cost": 0.0,
                "average_cost": 0.0,
            },
        )
        cash["quantity"] = max(0.0, cash["quantity"] - quantity)
