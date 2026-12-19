"""
Portfolio Router – /api/portfolio/*
"""

from __future__ import annotations

import calendar
import math
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pocketbase import PocketBase

from api.dependencies import (
    check_value_series_rate_limit_dependency,
    csrf_protect,
    get_current_user,
    get_pb_user,
)
from api.schemas import (
    BenchmarkCompareRequest,
    Currency,
    CurrentUser,
    RealValuationRequest,
    Step,
    TimeTravelRequest,
)


def _sanitize_floats(obj: Any) -> Any:
    """Recursively replace NaN/inf with None in dict/list structures for JSON safety."""
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _sanitize_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_floats(v) for v in obj]
    return obj


router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/snapshot")
def get_snapshot(
    as_of: date | None = None,
    base_currency: Currency = "USD",
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kullanıcının portföy snapshot'ı (v8 P6: tipli query — bozuk tarih 422)."""
    from services.ledger_service import get_portfolio_snapshot as srv_get_portfolio_snapshot

    result = srv_get_portfolio_snapshot(
        user_id=current_user.id,
        as_of=as_of,
        base_currency=base_currency,
    )
    return _sanitize_floats(result)


@router.post("/time-travel", dependencies=[Depends(csrf_protect)])
def time_travel(
    body: TimeTravelRequest,
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """T_start pozisyonlarını T_target fiyatlarıyla değerler."""
    from services.ledger_service import time_travel_portfolio

    result = time_travel_portfolio(
        user_id=current_user.id,
        t_start=body.t_start,
        t_target=body.t_target,
        base_currency=body.base_currency,
    )
    return result


@router.post("/real-valuation", dependencies=[Depends(csrf_protect)])
def real_valuation(
    body: RealValuationRequest,
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Enflasyondan arındırılmış reel getiri hesaplar."""
    from services.benchmark_service import compute_real_return

    result = compute_real_return(
        portfolio_value_start=body.portfolio_value_start,
        portfolio_value_end=body.portfolio_value_end,
        date_start=body.date_start,
        date_end=body.date_end,
        cpi_type=body.cpi_type,
    )
    return result


@router.post("/benchmark", dependencies=[Depends(csrf_protect)])
def benchmark_compare(
    body: BenchmarkCompareRequest,
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Portföy performansını benchmark'larla kıyaslar."""
    from services.benchmark_service import compare_to_benchmark as srv_compare_to_benchmark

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


def _validate_date_range(start_date: date, end_date: date | None) -> tuple[date, date]:
    """FastAPI `date` query'lerinden sonra iş kuralı kontrolleri (v8 P6)."""
    end = end_date or date.today()
    if start_date.year < 1900:
        raise HTTPException(status_code=422, detail="Başlangıç yılı 1900 veya sonra olmalı")
    if start_date > end:
        raise HTTPException(status_code=422, detail="start_date end_date'den büyük olamaz")
    month_span = (end.year - start_date.year) * 12 + (end.month - start_date.month)
    if month_span > 240:
        raise HTTPException(status_code=422, detail="Aralık en fazla 20 yıl olabilir")
    return start_date, end


def _shift_month(start: date, months: int) -> date:
    """start'ın gün-ayını months ay ileri taşı; gün ay sonuna kırpılır (gerçek takvim ayı)."""
    year = start.year + (start.month - 1 + months) // 12
    month = (start.month - 1 + months) % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _generate_dates(start: date, end: date, step: Step) -> list[date]:
    """Tarih listesi — nokta sayısı DÖNGÜDEN ÖNCE aritmetikle hesaplanır (v8 P6)."""
    span_days = (end - start).days
    if step == "daily":
        estimated_points = span_days + 1
    elif step == "weekly":
        estimated_points = span_days // 7 + 1
    else:  # monthly: gerçek takvim ayı
        estimated_points = (end.year - start.year) * 12 + (end.month - start.month) + 1

    if estimated_points > 400:
        raise HTTPException(
            status_code=422,
            detail=f"Maksimum 400 nokta izin verilir (hesaplanan: {estimated_points})",
        )

    if step == "monthly":
        dates = [_shift_month(start, i) for i in range(estimated_points)]
    else:
        delta = timedelta(days=1) if step == "daily" else timedelta(weeks=1)
        dates = []
        current = start
        while current <= end:
            dates.append(current)
            current += delta

    dates = [d for d in dates if d <= end]
    if not dates:
        raise HTTPException(status_code=422, detail="Tarih aralığı boş")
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


@router.get("/value-series", dependencies=[Depends(check_value_series_rate_limit_dependency)])
def value_series(
    start_date: date,
    end_date: date | None = None,
    step: Step = "daily",
    base_currency: Currency = "USD",
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Zaman serisi portföy değerleri (v8 P6: tipli query + aritmetik nokta sayısı)."""

    from services.ledger_service import get_portfolio_snapshots

    start, end = _validate_date_range(start_date, end_date)
    dates = _generate_dates(start, end, step)
    detected_currency = _detect_currency(base_currency, current_user.id, end)

    snapshots = get_portfolio_snapshots(
        user_id=current_user.id,
        dates=dates,
        base_currency=detected_currency,
    )
    response = {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "step": step,
        "currency": detected_currency,
        "series": [
            {"date": d.isoformat(), "total_value": s["total_value"]}
            for d, s in sorted(snapshots.items())
        ],
    }
    return _sanitize_floats(response)


@router.get("/market-prices")
def get_market_prices(
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Güncel piyasa fiyatlarını getirir."""
    from services.benchmark_service import get_current_market_prices

    prices = get_current_market_prices()
    return prices
