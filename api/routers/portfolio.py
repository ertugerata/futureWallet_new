"""
Portfolio Router – /api/portfolio/*
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pocketbase import PocketBase

from api.dependencies import get_current_user, get_pb_user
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


@router.post("/time-travel")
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


@router.post("/real-valuation")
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


@router.post("/benchmark")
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
    from datetime import date

    from services.ledger_service import get_portfolio_snapshots

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date) if end_date else date.today()
        snapshots = get_portfolio_snapshots(
            user_id=current_user.id,
            start_date=start,
            end_date=end,
            step=step,
            base_currency=base_currency,
        )
        return {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "step": step,
            "base_currency": base_currency,
            "series": [
                {"date": d.isoformat(), "total_value": s["total_value"]}
                for d, s in sorted(snapshots.items())
            ],
        }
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
