"""
FutureWallet - Price Service (PocketBase Cache + yfinance + ccxt)
==================================================================
Varlık fiyatlarını PocketBase price_history önbelleğinden, yfinance veya ccxt'den çeker.
Hafta sonu/tatil günleri için geriye dönük arama (fallback) desteği sunar.

Prompt 9 ile uyumludur.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Literal, Optional

logger = logging.getLogger(__name__)

from services.pb import pb_compare, pb_eq, pb_filter


def _load_from_cache(symbol: str, on_date: date) -> Optional[float]:
    """PocketBase price_history koleksiyonundan fiyat oku."""
    try:
        from services.pb import get_admin_client

        client = get_admin_client()
        date_str = on_date.isoformat()
        filter_str = pb_filter(
            [
                pb_eq("symbol", symbol),
                pb_compare("date", "~", date_str),
            ]
        )
        records = client.collection("price_history").get_full_list(
            query_params={"filter": filter_str}
        )
        if records:
            return float(records[0].price)
    except Exception as exc:
        logger.debug("Cache okuma hatası (%s, %s): %s", symbol, on_date, exc)
    return None


def _save_to_cache(symbol: str, on_date: date, price: float) -> None:
    """PocketBase price_history koleksiyonuna fiyat kaydet.

    Şemada olmayan alan PB'de sessiz düşer (asset_type yazımı e2e denetiminde
    kaldırıldı; provenance için şemadaki `source` alanı kullanılır).
    """
    try:
        from services.pb import get_admin_client

        client = get_admin_client()
        date_str = on_date.isoformat()
        client.collection("price_history").create(
            {
                "symbol": symbol,
                "date": f"{date_str} 00:00:00.000Z",
                "price": price,
            }
        )
    except Exception as exc:
        logger.debug("Cache kaydetme hatası (%s, %s): %s", symbol, on_date, exc)


def _fetch_from_yfinance(symbol: str, on_date: date) -> Optional[float]:
    """yfinance ile belirli bir tarihteki kapanış fiyatını al."""
    try:
        import yfinance as yf

        end = on_date + timedelta(days=1)
        ticker = yf.Ticker(symbol)
        df = ticker.history(start=on_date.isoformat(), end=end.isoformat())
        if not df.empty and "Close" in df.columns:
            return float(df["Close"].iloc[-1])
    except Exception as exc:
        logger.debug("yfinance fiyat çekme hatası (%s, %s): %s", symbol, on_date, exc)
    return None


def _fetch_from_ccxt(symbol: str, on_date: date) -> Optional[float]:
    """ccxt ile kripto varlık fiyatını al."""
    # Çoğu kripto sembolü yfinance üzerinden de (örn. BTC-USD) çekilebilir
    return None


def get_price_on(
    symbol: str,
    asset_type: str,
    on_date: date,
    lookback_days: int = 4,
    target_currency: Literal["USD", "TRY"] | None = None,
) -> Optional[float]:
    """
    Belirli bir tarihteki varlık fiyatını döner.
    1. PB cache
    2. yfinance / ccxt
    Hafta sonu/tatil durumunda geriye doğru lookback_days kadar gün arar.

    target_currency belirtilirse ve varlığın doğal para birimi farklıysa,
    o tarihteki kur ile dönüştürülür. Kur bulunamazsa None döner.
    """
    from services.asset_types import get_asset_currency

    natural_currency = get_asset_currency(symbol)
    if target_currency is not None and natural_currency != target_currency:
        # Fiyatı doğal para biriminde al, sonra dönüştür
        price = _get_price_on_native(symbol, asset_type, on_date, lookback_days)
        if price is None:
            return None
        # FX kurunu al
        if target_currency == "USD" and natural_currency == "TRY":
            fx = get_fx_rate_on("TRY", "USD", on_date)
        elif target_currency == "TRY" and natural_currency == "USD":
            fx = get_fx_rate_on("USD", "TRY", on_date)
        else:
            return price  # Aynı para birimi veya desteklenmeyen
        if fx is None or fx <= 0:
            logger.warning(
                "FX kur bulunamadı: %s/%s %s", natural_currency, target_currency, on_date
            )
            return None
        return price * fx

    return _get_price_on_native(symbol, asset_type, on_date, lookback_days)


def _get_price_on_native(
    symbol: str,
    asset_type: str,
    on_date: date,
    lookback_days: int = 4,
) -> Optional[float]:
    """İç fonksiyon: hedef para birimi dönüşümü olmadan fiyat getirir."""
    curr_date = on_date
    for _ in range(lookback_days + 1):
        # 1. Cache kontrolü
        cached = _load_from_cache(symbol, curr_date)
        if cached is not None:
            return cached

        # 2. Dış servis kontrolü
        price = _fetch_from_yfinance(symbol, curr_date)
        if price is not None:
            _save_to_cache(symbol, curr_date, price)
            return price

        price = _fetch_from_ccxt(symbol, curr_date)
        if price is not None:
            _save_to_cache(symbol, curr_date, price)
            return price

        # Geriye dönük gün ara (hafta sonu / resmi tatil)
        curr_date -= timedelta(days=1)

    return None


def get_fx_rate_on(
    from_curr: Literal["USD", "TRY"],
    to_curr: Literal["USD", "TRY"],
    on_date: date,
    lookback_days: int = 4,
) -> Optional[float]:
    """USD/TRY veya TRY/USD kurunu belirli tarihte getirir (PB cache + yfinance USDTRY=X).

    from_curr -> to_curr yönünde kur (örn. USD -> TRY = 1 USD = X TRY).
    """
    if from_curr == to_curr:
        return 1.0

    # Sembol belirle: USD->TRY = USDTRY=X, TRY->USD = USDTRY=X ters çevrilir
    pair = "USDTRY=X"

    rate = _get_price_on_native(pair, "forex", on_date, lookback_days)
    if rate is None:
        return None

    if from_curr == "USD" and to_curr == "TRY":
        return rate
    elif from_curr == "TRY" and to_curr == "USD":
        return 1.0 / rate
    return None


def get_fx_rates_in_range(
    from_curr: Literal["USD", "TRY"],
    to_curr: Literal["USD", "TRY"],
    start_date: date,
    end_date: date,
    lookback_days: int = 4,
) -> dict[date, Optional[float]]:
    """Belirtilen tarih aralığında her gün için FX kurunu döner."""
    if from_curr == to_curr:
        delta = (end_date - start_date).days
        return {start_date + timedelta(days=i): 1.0 for i in range(delta + 1)}

    pair = "USDTRY=X"
    delta = (end_date - start_date).days
    result: dict[date, Optional[float]] = {}
    for i in range(delta + 1):
        d = start_date + timedelta(days=i)
        rate = _get_price_on_native(pair, "forex", d, lookback_days)
        if rate is not None:
            if from_curr == "USD" and to_curr == "TRY":
                result[d] = rate
            elif from_curr == "TRY" and to_curr == "USD":
                result[d] = 1.0 / rate
            else:
                result[d] = None
        else:
            result[d] = None
    return result


def get_prices_in_range(
    symbol: str,
    asset_type: str,
    start_date: date,
    end_date: date,
) -> list[tuple[date, Optional[float]]]:
    """Belirtilen tarih aralığında her gün için (date, price) ikilisi döner."""
    delta = (end_date - start_date).days
    result: list[tuple[date, Optional[float]]] = []
    for i in range(delta + 1):
        d = start_date + timedelta(days=i)
        result.append((d, get_price_on(symbol, asset_type, d)))
    return result


def _read_prices_from_cache(
    client,
    symbols: list[str],
    all_dates: list[date],
) -> dict[str, dict[date, Optional[float]]]:
    """Read prices from PB cache for given symbols and dates."""
    prices: dict[str, dict[date, Optional[float]]] = {s: {} for s in symbols}
    for s in symbols:
        prices[s] = {d: None for d in all_dates}

    if not symbols:
        return prices

    try:
        date_strs = [d.isoformat() for d in all_dates]
        symbol_conditions = [pb_eq("symbol", s) for s in symbols]
        date_conditions = [pb_compare("date", "~", d) for d in date_strs]
        # Combine: (symbol1 || symbol2 || ...) && (date1 || date2 || ...)
        symbol_or = " || ".join(symbol_conditions)
        date_or = " || ".join(date_conditions)
        filter_expr = pb_filter([f"({symbol_or})", f"({date_or})"])

        records = client.collection("price_history").get_full_list(
            query_params={"filter": filter_expr}
        )

        for r in records:
            sym = str(getattr(r, "symbol", ""))
            dt_str = str(getattr(r, "date", ""))
            if sym and dt_str:
                try:
                    d = date.fromisoformat(
                        dt_str.split(" ", maxsplit=1)[0].split("T", maxsplit=1)[0]
                    )
                    if d in prices[sym]:
                        prices[sym][d] = float(getattr(r, "price", 0))
                except Exception:
                    pass
    except Exception as exc:
        logger.debug("Bulk cache okuma hatası: %s", exc)

    return prices


def _fetch_price_with_lookback(
    sym: str,
    target_date: date,
    lookback_days: int,
) -> float | None:
    """Fetch price for a symbol at target date with lookback for weekends/holidays."""
    curr_date = target_date
    for _ in range(lookback_days + 1):
        price = _fetch_from_yfinance(sym, curr_date)
        if price is not None:
            _save_to_cache(sym, curr_date, price)
            return price
        price = _fetch_from_ccxt(sym, curr_date)
        if price is not None:
            _save_to_cache(sym, curr_date, price)
            return price
        curr_date -= timedelta(days=1)
    return None


def get_prices_bulk(
    symbols: list[str],
    asset_types: dict[str, str],
    start_date: date,
    end_date: date,
    lookback_days: int = 4,
) -> dict[str, dict[date, Optional[float]]]:
    """
    Birden fazla sembol için tarih aralığındaki fiyatları toplu çeker.

    Returns:
        Dict[symbol -> Dict[date -> price]]
    """
    # PB cache'ten toplu oku
    from services.pb import get_admin_client

    client = get_admin_client()

    # Initialize with None for all dates
    delta = (end_date - start_date).days
    all_dates = [start_date + timedelta(days=i) for i in range(delta + 1)]

    prices = _read_prices_from_cache(client, symbols, all_dates)

    if not symbols:
        return prices

    # Eksik fiyatları dış servislerle doldur
    for sym in symbols:
        for d in all_dates:
            if prices[sym][d] is not None:
                continue
            price = _fetch_price_with_lookback(sym, d, lookback_days)
            if price is not None:
                prices[sym][d] = price

    return prices
