"""
Simulation Router – /api/simulation/* and /api/counterfactual/*
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pocketbase import PocketBase

from api.dependencies import (
    check_narrative_rate_limit_dependency,
    csrf_protect,
    get_current_user,
    get_pb_admin,
    get_pb_user,
)
from api.schemas import (
    CurrentUser,
    NarrativeRequest,
    ShadowPositionCreateRequest,
    StressTestRequest,
)

router = APIRouter(prefix="/api/simulation", tags=["simulation"])


@router.get("/monte-carlo")
async def monte_carlo(
    assets: str = Query(..., description="Virgülle ayrılmış semboller (örn: BTC,ETH,GC=F)"),
    days: int | None = Query(None, ge=1, le=756, description="Gün sayısı; boşsa 3/6/12 ay"),
    simulations: int = Query(10000, ge=100, le=20000, description="Patika sayısı"),
    percentiles: str = Query("5,50,95", description="Percentiller (örn: 5,50,95)"),
    seed: int | None = Query(None, description="RNG seed"),
    base_currency: str = Query("USD", pattern="^(USD|TRY)$", description="Sonuç para birimi"),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Monte Carlo simülasyonu: portfolio gelecek değer dağılımları."""
    from services.simulation_service import monte_carlo_simulation

    asset_list: list[dict[str, str | float]] = []
    for sym in assets.split(","):
        sym = sym.strip().upper()
        if not sym:
            continue
        if len(asset_list) >= 15:
            raise HTTPException(422, "En fazla 15 varlık belirtebilirsiniz.")
        from services.asset_types import _guess_asset_type

        atype = _guess_asset_type(sym)
        asset_list.append({"symbol": sym, "type": atype, "amount": 1.0})

    try:
        pct_list = [int(p.strip()) for p in percentiles.split(",") if p.strip()]
    except ValueError:
        raise HTTPException(400, f"Geçersiz percentiles: {percentiles}")
    if not all(0 <= p <= 100 for p in pct_list):
        raise HTTPException(400, "Percentiller 0-100 aralığında olmalıdır.")
    if len(pct_list) > 7:
        raise HTTPException(400, "En fazla 7 percentil belirtebilirsiniz.")

    max_horizon = 252 if days is None else days
    cells = simulations * max_horizon * max(1, len(asset_list))
    if cells > 10_000_000:
        raise HTTPException(
            422,
            f"Simülasyon hücre bütçesi aşıldı ({cells} hücre; en fazla 10M). "
            "Gün/simülasyon sayısını azaltın veya horizon'u tek days ile verin.",
        )

    try:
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
    except Exception as e:
        raise HTTPException(500, detail=f"Monte Carlo hatası: {e}") from e


@router.post("/stress-test", dependencies=[Depends(csrf_protect)])
async def stress_test(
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
    try:
        result = srv_stress_test(
            portfolio_value=body.portfolio_value,
            shocks=body.shocks,
            days=body.days,
            n_simulations=body.n_simulations,
            base_currency=body.base_currency,
        )
        return result
    except Exception as e:
        raise HTTPException(500, detail=f"Stres testi hatası: {e}") from e


@router.post("/narrative", dependencies=[Depends(csrf_protect)])
async def narrative(
    request: Request,
    body: NarrativeRequest,
    current_user: CurrentUser = Depends(get_current_user),
    _rate_limit: None = Depends(check_narrative_rate_limit_dependency),
):
    """Monte Carlo / stres test sonucu için Türkçe risk anlatısı."""
    from api.app import srv_generate_risk_narrative
    from services.ai_service import AIGenerationError, AIUnavailableError

    try:
        narrative_text = srv_generate_risk_narrative(
            simulation_result=body.simulation_result,
            context=body.portfolio_context,
        )
        return {"narrative": narrative_text}
    except AIUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=e.public_message,
        ) from e
    except AIGenerationError:
        # Güvenlik: sağlayıcı detaylarını asla istemciye sızdırma
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI sağlayıcısı geçici olarak yanıt vermedi",
        )
    except Exception as e:
        raise HTTPException(500, detail=f"Risk anlatısı hatası: {e}") from e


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

    try:
        print(
            f"DEBUG ENDPOINT: user={current_user.id}, decision={body.decision_id}, symbol={body.asset_symbol}, type={body.shadow_type}, entry_price={body.entry_price}, quantity={body.quantity}, entry_date={body.entry_date}, exit_date={body.exit_date}"
        )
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
        print(f"DEBUG ENDPOINT: result={result}")
        return result
    except ValueError as e:
        print(f"DEBUG ENDPOINT: ValueError={e}")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except PermissionError:
        raise HTTPException(status_code=404, detail="Kaynak bulunamadı")
    except Exception as e:
        print(f"DEBUG ENDPOINT: Exception={e}")
        raise HTTPException(500, detail=f"Gölge pozisyon oluşturma hatası: {e}") from e


@counterfactual_router.get("/shadow-positions")
async def list_shadow_positions(
    decision_id: str | None = Query(None, description="Filtrelenecek karar ID"),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Gölge pozisyonları listeler."""
    from services.counterfactual_service import get_shadow_positions

    try:
        result = get_shadow_positions(user_id=current_user.id, decision_id=decision_id)
        return result
    except Exception as e:
        raise HTTPException(500, detail=f"Gölge pozisyon listesi hatası: {e}") from e


@counterfactual_router.get("")
async def counterfactual_compare(
    decision_id: str = Query(..., pattern=r"^[a-z0-9]{15}$", description="Kıyaslanacak karar ID"),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Karar için 'Ne olurdu?' senaryosu."""
    from services.counterfactual_service import what_if_scenario

    try:
        result = what_if_scenario(
            user_id=current_user.id,
            decision_id=decision_id,
        )
        return result
    except Exception as e:
        raise HTTPException(500, detail=f"Counterfactual kıyaslama hatası: {e}") from e


@counterfactual_router.delete("/shadow-positions/{shadow_id}", dependencies=[Depends(csrf_protect)])
async def delete_shadow_position(
    shadow_id: str,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Gölge pozisyon siler."""
    from services.counterfactual_service import delete_shadow_position as svc_delete_shadow_position

    try:
        result = svc_delete_shadow_position(
            user_id=current_user.id,
            shadow_id=shadow_id,
        )
        return result
    except PermissionError as e:
        raise HTTPException(status_code=404, detail="Gölge pozisyon bulunamadı") from e
    except Exception as e:
        raise HTTPException(500, detail=f"Gölge pozisyon silme hatası: {e}") from e
