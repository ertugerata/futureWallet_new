"""
Simulation Router – /api/simulation/* and /api/counterfactual/*
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from pocketbase import PocketBase

from api.dependencies import (
    check_narrative_rate_limit_dependency,
    check_simulation_rate_limit_dependency,
    csrf_protect,
    get_current_user,
    get_pb_admin,
    get_pb_user,
)
from api.schemas import (
    PB_ID_PATTERN,
    SYMBOL_PATTERN,
    Currency,
    CurrentUser,
    NarrativeRequest,
    ShadowPositionCreateRequest,
    StressTestRequest,
)

router = APIRouter(prefix="/api/simulation", tags=["simulation"])


def _parse_asset_list(assets: str) -> list[dict[str, str | float]]:
    """Virgülle ayrılmış sembolleri doğrula (v8 P6): ortak regex, tekrar atma, en çok 15."""
    from services.asset_types import _guess_asset_type

    out: list[dict[str, str | float]] = []
    invalid: list[str] = []
    seen: set[str] = set()
    for sym in assets.split(","):
        sym = sym.strip().upper()
        if not sym or sym in seen:
            continue
        if not re.match(SYMBOL_PATTERN, sym):
            invalid.append(sym[:20])
            continue
        if len(out) >= 15:
            raise HTTPException(422, "En fazla 15 varlık belirtebilirsiniz.")
        seen.add(sym)
        out.append({"symbol": sym, "type": _guess_asset_type(sym), "amount": 1.0})

    if invalid:
        raise HTTPException(422, f"Geçersiz sembol: {', '.join(invalid)}")
    if not out:
        raise HTTPException(422, "En az bir geçerli sembol gerekli.")
    return out


@router.get("/monte-carlo", dependencies=[Depends(check_simulation_rate_limit_dependency)])
def monte_carlo(
    assets: str = Query(..., description="Virgülle ayrılmış semboller (örn: BTC,ETH,GC=F)"),
    days: int | None = Query(None, ge=1, le=756, description="Gün sayısı; boşsa 3/6/12 ay"),
    simulations: int = Query(10000, ge=100, le=20000, description="Patika sayısı"),
    percentiles: str = Query("5,50,95", description="Percentiller (örn: 5,50,95)"),
    seed: int | None = Query(None, description="RNG seed"),
    base_currency: Currency = Query("USD", description="Sonuç para birimi"),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Monte Carlo simülasyonu: portfolio gelecek değer dağılımları."""
    from services.simulation_service import monte_carlo_simulation

    asset_list = _parse_asset_list(assets)

    try:
        pct_list = [int(p.strip()) for p in percentiles.split(",") if p.strip()]
    except ValueError:
        raise HTTPException(400, f"Geçersiz percentiles: {percentiles}")
    if not all(0 <= p <= 100 for p in pct_list):
        raise HTTPException(400, "Percentiller 0-100 aralığında olmalıdır.")
    if len(pct_list) > 7:
        raise HTTPException(400, "En fazla 7 percentil belirtebilirsiniz.")

    # days=None durumunda 63+126+252=441 gün toplamı için hücre bütçesi hesapla
    if days is None:
        total_horizon_days = 63 + 126 + 252  # 441
    else:
        total_horizon_days = days
    cells = simulations * total_horizon_days * max(1, len(asset_list))
    if cells > 10_000_000:
        raise HTTPException(
            422,
            f"Simülasyon hücre bütçesi aşıldı ({cells} hücre; en fazla 10M). "
            "Gün/simülasyon sayısını azaltın veya horizon'u tek days ile verin.",
        )

    if days is None:
        horizons = {
            str(h): monte_carlo_simulation(
                user_id=current_user.id,
                asset_list=asset_list,
                days=h,
                n_simulations=simulations,
                percentiles=pct_list,
                seed=seed,
                base_currency=base_currency,
            )
            for h in (63, 126, 252)
        }
        return {"horizons": horizons}
    return monte_carlo_simulation(
        user_id=current_user.id,
        asset_list=asset_list,
        days=days,
        n_simulations=simulations,
        percentiles=pct_list,
        seed=seed,
        base_currency=base_currency,
    )


@router.post(
    "/stress-test",
    dependencies=[Depends(csrf_protect), Depends(check_simulation_rate_limit_dependency)],
)
def stress_test(
    body: StressTestRequest,
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Makro şok senaryoları altında portföy değerlerini simüle eder."""
    from services.simulation_service import stress_test as srv_stress_test

    if body.n_simulations * body.days > 20_000_000:
        raise HTTPException(
            422,
            f"Simülasyon hücre bütçesi aşıldı ({body.n_simulations}×{body.days}); en fazla 20M hücre.",
        )
    result = srv_stress_test(
        portfolio_value=body.portfolio_value,
        shocks=body.shocks,
        days=body.days,
        n_simulations=body.n_simulations,
        base_currency=body.base_currency,
    )
    return result


@router.post(
    "/narrative",
    dependencies=[Depends(csrf_protect), Depends(check_narrative_rate_limit_dependency)],
)
def narrative(
    request: Request,
    body: NarrativeRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Monte Carlo / stres test sonucu için Türkçe risk anlatısı."""
    from api.app import srv_generate_risk_narrative

    narrative_text = srv_generate_risk_narrative(
        simulation_result=body.simulation_result,
        context=body.portfolio_context,
    )
    return {"narrative": narrative_text}


# Counterfactual endpoints
counterfactual_router = APIRouter(prefix="/api/counterfactual", tags=["counterfactual"])


@counterfactual_router.post(
    "/shadow-positions", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)]
)
async def create_shadow_position(
    body: ShadowPositionCreateRequest,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Gölge pozisyon oluşturur."""
    from services.counterfactual_service import create_shadow_position as svc_create_shadow_position

    result = svc_create_shadow_position(
        user_id=current_user.id,
        decision_id=body.decision_id,
        asset_symbol=body.asset_symbol.upper(),
        shadow_type=body.shadow_type,
        entry_date=body.entry_date,
        entry_price=body.entry_price,
        quantity=body.quantity,
        exit_date=body.exit_date,
        asset_type=body.asset_type,
    )
    return result


@counterfactual_router.get("/shadow-positions")
async def list_shadow_positions(
    decision_id: str | None = Query(
        None, pattern=PB_ID_PATTERN, description="Filtrelenecek karar ID"
    ),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Gölge pozisyonları listeler."""
    from services.counterfactual_service import get_shadow_positions

    result = get_shadow_positions(user_id=current_user.id, decision_id=decision_id)
    return result


@counterfactual_router.get("")
async def counterfactual_compare(
    decision_id: str = Query(..., pattern=PB_ID_PATTERN, description="Kıyaslanacak karar ID"),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Karar için 'Ne olurdu?' senaryosu."""
    from services.counterfactual_service import what_if_scenario

    result = what_if_scenario(
        user_id=current_user.id,
        decision_id=decision_id,
    )
    return result


@counterfactual_router.delete("/shadow-positions/{shadow_id}", dependencies=[Depends(csrf_protect)])
async def delete_shadow_position(
    shadow_id: Annotated[str, Path(pattern=PB_ID_PATTERN)],
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Gölge pozisyon siler."""
    from services.counterfactual_service import delete_shadow_position as svc_delete_shadow_position

    result = svc_delete_shadow_position(
        user_id=current_user.id,
        shadow_id=shadow_id,
    )
    return result
