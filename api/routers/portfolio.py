"""
Portfolio Router – /api/portfolio/*
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pocketbase import PocketBase

from api.dependencies import csrf_protect, get_current_user, get_pb_user
from api.schemas import (
    BenchmarkCompareRequest,
    CurrentUser,
    RealValuationRequest,
    TimeTravelRequest,
)

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/snapshot")
async def get_snapshot(
    as_of: str | None = None,
    base_currency: str = "USD",
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kullanıcının portföy snapshot'ı."""
    from datetime import date

    from services.ledger_service import get_portfolio_snapshot as srv_get_portfolio_snapshot

    try:
        as_of_date = date.fromisoformat(as_of) if as_of else None
        result = srv_get_portfolio_snapshot(
            user_id=current_user.id,
            as_of=as_of_date,
            base_currency=base_currency,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Snapshot hatası: {e}") from e


@router.post("/time-travel", dependencies=[Depends(csrf_protect)])
async def time_travel(
    body: TimeTravelRequest,
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """T_start pozisyonlarını T_target fiyatlarıyla değerler."""
    from services.ledger_service import time_travel_portfolio

    try:
        result = time_travel_portfolio(
            user_id=current_user.id,
            t_start=body.t_start,
            t_target=body.t_target,
            base_currency=body.base_currency,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Time-travel hatası: {e}") from e


@router.post("/real-valuation", dependencies=[Depends(csrf_protect)])
async def real_valuation(
    body: RealValuationRequest,
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Enflasyondan arındırılmış reel getiri hesaplar."""
    from services.benchmark_service import compute_real_return

    try:
        result = compute_real_return(
            portfolio_value_start=body.portfolio_value_start,
            portfolio_value_end=body.portfolio_value_end,
            date_start=body.date_start,
            date_end=body.date_end,
            cpi_type=body.cpi_type,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Reel değerleme hatası: {e}") from e


@router.post("/benchmark", dependencies=[Depends(csrf_protect)])
async def benchmark_compare(
    body: BenchmarkCompareRequest,
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Portföy performansını benchmark'larla kıyaslar."""
    from services.benchmark_service import compare_to_benchmark as srv_compare_to_benchmark

    try:
        result = srv_compare_to_benchmark(
            portfolio_value_start=body.portfolio_value_start,
            portfolio_value_end=body.portfolio_value_end,
            date_start=body.date_start,
            date_end=body.date_end,
            benchmark_gold=body.benchmark_gold,
            benchmark_sp500=body.benchmark_sp500,
            benchmark_gold_try_gram=body.benchmark_gold_try_gram,
            benchmark_housing_index=body.benchmark_housing_index,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Benchmark kıyaslama hatası: {e}") from e


def _validate_and_parse_dates(start_date: str, end_date: str | None) -> tuple[date, date]:
    """Tarihleri doğrula ve parse et. Geçersizse HTTPException fırlatır."""

    # Fast year validation before parsing (reject extreme years quickly)
    if len(start_date) >= 4:
        try:
            start_year = int(start_date[:4])
            if start_year < 1900 or start_year > 2100:
                raise HTTPException(status_code=422, detail="Yıl aralığı 1900-2100 olmalıdır")
        except ValueError:
            pass

    if end_date and len(end_date) >= 4:
        try:
            end_year = int(end_date[:4])
            if end_year < 1900 or end_year > 2100:
                raise HTTPException(status_code=422, detail="Yıl aralığı 1900-2100 olmalıdır")
        except ValueError:
            pass

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date) if end_date else date.today()
    except ValueError:
        raise HTTPException(
            status_code=422, detail="Geçersiz tarih formatı veya aralığı (yıl 1-9999)"
        )

    if start > end:
        raise HTTPException(status_code=422, detail="start_date end_date'den büyük olamaz")

    return start, end


def _generate_dates(start: date, end: date, step: str) -> list[date]:
    """Tarih aralığına göre tarih listesi oluştur."""

    if step == "daily":
        delta = timedelta(days=1)
    elif step == "weekly":
        delta = timedelta(weeks=1)
    elif step == "monthly":
        delta = timedelta(days=30)
    else:
        raise HTTPException(status_code=422, detail="Geçersiz step")

    dates: list[date] = []
    current = start
    while current <= end:
        dates.append(current)
        current += delta

    if not dates:
        raise HTTPException(status_code=422, detail="Tarih aralığı boş")

    if len(dates) > 400:
        raise HTTPException(status_code=422, detail="Maksimum 400 nokta izin verilir")

    return dates


def _detect_currency(base_currency: str, user_id: str, end: date) -> str:
    """Para birimini tespit et (base_currency USD ise auto-detect)."""
    if base_currency != "USD":
        return base_currency

    from services.asset_types import infer_portfolio_currency
    from services.ledger_service import get_portfolio_snapshot

    latest_snapshot = get_portfolio_snapshot(user_id, end)
    if latest_snapshot and latest_snapshot.get("holdings"):
        # Non-cash sembolleri topla
        symbols = [
            h["asset_symbol"]
            for h in latest_snapshot["holdings"]
            if h["quantity"] > 0 and h.get("type") != "cash"
        ]
        if symbols:
            return infer_portfolio_currency(symbols)

        # Non-cash yoksa, CASH varsa kullanıcı lokasyonuna göre default (TRY for TR)
        has_cash = any(
            h["quantity"] > 0 and h.get("type") == "cash" for h in latest_snapshot["holdings"]
        )
        if has_cash:
            return "TRY"

    return base_currency


@router.get("/value-series")
async def value_series(
    start_date: str,
    end_date: str | None = None,
    step: str = "daily",
    base_currency: str = "USD",
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Zaman serisi portföy değerleri (value series)."""

    from services.ledger_service import get_portfolio_snapshots

    try:
        start, end = _validate_and_parse_dates(start_date, end_date)
        dates = _generate_dates(start, end, step)
        detected_currency = _detect_currency(base_currency, current_user.id, end)

        snapshots = get_portfolio_snapshots(
            user_id=current_user.id,
            dates=dates,
            base_currency=detected_currency,
        )
        return {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "step": step,
            "currency": detected_currency,
            "series": [
                {"date": d.isoformat(), "total_value": s["total_value"]}
                for d, s in sorted(snapshots.items())
            ],
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Value series hatası: {e}") from e


@router.get("/market-prices")
async def get_market_prices(
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Güncel piyasa fiyatlarını getirir."""
    from services.benchmark_service import get_current_market_prices

    try:
        prices = get_current_market_prices()
        return prices
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Piyasa fiyatları hatası: {e}") from e
