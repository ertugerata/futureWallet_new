"""
Decisions Router – /api/decisions/*
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pocketbase import PocketBase

from api.dependencies import (
    check_retrospective_rate_limit_dependency,
    csrf_protect,
    get_current_user,
    get_pb_admin,
    get_pb_user,
)
from api.schemas import (
    PB_ID_PATTERN,
    SYMBOL_PATTERN,
    CurrentUser,
    DecisionCloseRequest,
    DecisionCreateRequest,
    DecisionRetrospectiveRequest,
    DecisionUpdateRequest,
    Sentiment,
)

router = APIRouter(prefix="/api/decisions", tags=["decisions"])


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
def create_decision(
    body: DecisionCreateRequest,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Yeni bir karar kaydı oluşturur."""
    from services.decision_service import create_decision as svc_create_decision

    result = svc_create_decision(
        user_id=current_user.id,
        asset_symbol=body.asset_symbol,
        action=body.action,
        sentiment=body.sentiment,
        rationale=body.rationale,
        target_price=body.target_price,
        target_date=body.target_date,
        decision_date=body.decision_date,
        transaction_id=body.transaction_id,
        track_shadow=body.track_shadow,
    )
    return result


@router.get("")
def list_decisions(
    status: str | None = Query(None, pattern="^(OPEN|EXPIRED|REVIEWED|CLOSED)$"),
    limit: int = Query(100, ge=1, le=500),
    asset_symbol: str | None = Query(None, pattern=SYMBOL_PATTERN),
    sentiment: Sentiment | None = Query(None),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kullanıcının karar listesi (filtrelenmiş)."""
    from services.decision_service import list_decisions as svc_list_decisions

    decisions = svc_list_decisions(
        user_id=current_user.id,
        status=status,
        limit=limit,
        asset_symbol=asset_symbol,
        sentiment=sentiment,
    )
    return decisions


@router.get("/stats")
def get_decision_stats(
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Sentiment ve action bazında karar istatistikleri (ortalama getiri, hedef tutma oranı dahil)."""
    from services.decision_service import (
        get_action_summary,
        get_sentiment_summary,
        get_status_summary,
    )

    sentiment_stats = get_sentiment_summary(current_user.id)
    status_stats = get_status_summary(current_user.id)
    action_stats = get_action_summary(current_user.id)
    return {"sentiment": sentiment_stats, "status": status_stats, "action": action_stats}


@router.get("/{decision_id}")
def get_decision(
    decision_id: str = Path(pattern=PB_ID_PATTERN),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Tek bir karar detayı."""
    from services.decision_service import get_decision as svc_get_decision

    decision = svc_get_decision(decision_id)
    if decision.get("user") != current_user.id:
        raise HTTPException(status_code=404, detail="Karar bulunamadı")
    return decision


@router.put("/{decision_id}", dependencies=[Depends(csrf_protect)])
def update_decision(
    decision_id: Annotated[str, Path(pattern=PB_ID_PATTERN)],
    body: DecisionUpdateRequest,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Karar alanlarını günceller (sadece kullanıcı alanları)."""
    from services.decision_service import update_decision as svc_update_decision

    result = svc_update_decision(
        user_id=current_user.id,
        decision_id=decision_id,
        rationale=body.rationale,
        sentiment=body.sentiment,
        target_price=body.target_price,
        target_date=body.target_date,
    )
    return result


@router.delete("/{decision_id}", dependencies=[Depends(csrf_protect)])
def delete_decision(
    decision_id: Annotated[str, Path(pattern=PB_ID_PATTERN)],
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kararı sil (bağlı gölge pozisyonlar cascade silinir)."""
    from services.decision_service import delete_decision as svc_delete_decision

    result = svc_delete_decision(
        user_id=current_user.id,
        decision_id=decision_id,
    )
    return result


@router.post("/{decision_id}/close", dependencies=[Depends(csrf_protect)])
def close_decision(
    decision_id: Annotated[str, Path(pattern=PB_ID_PATTERN)],
    body: DecisionCloseRequest | None = None,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kararı kapa: outcome_price/outcome_return_pct/target_hit hesapla, status=REVIEWED."""
    from services.decision_service import close_decision as svc_close_decision

    result = svc_close_decision(
        user_id=current_user.id,
        decision_id=decision_id,
        outcome_price=body.outcome_price if body else None,
    )
    return result


@router.get("/{decision_id}/target-check")
def check_decision_target(
    decision_id: Annotated[str, Path(pattern=PB_ID_PATTERN)],
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kararın hedef fiyat / vade gerçekleşme durumunu kontrol eder."""
    from services.decision_service import check_decision_target as svc_check_decision_target

    result = svc_check_decision_target(
        user_id=current_user.id,
        decision_id=decision_id,
    )
    if result.get("error") == "decision not found":
        raise HTTPException(status_code=404, detail="Kaynak bulunamadı")
    return result


@router.post("/{decision_id}/evaluate", dependencies=[Depends(csrf_protect)])
def evaluate_decision(
    decision_id: Annotated[str, Path(pattern=PB_ID_PATTERN)],
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kararın sonucunu ölçer: outcome_price/outcome_return_pct/target_hit hesapla, status=REVIEWED."""
    from services.decision_service import evaluate_decision as svc_evaluate_decision

    result = svc_evaluate_decision(
        user_id=current_user.id,
        decision_id=decision_id,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Kaynak bulunamadı")
    return result


@router.post(
    "/{decision_id}/retrospective",
    dependencies=[Depends(csrf_protect), Depends(check_retrospective_rate_limit_dependency)],
)
def generate_retrospective(
    decision_id: Annotated[str, Path(pattern=PB_ID_PATTERN)],
    body: DecisionRetrospectiveRequest | None = None,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Karar için AI post-mortem metni üretir."""
    from services.decision_service import generate_ai_retrospective as svc_generate_ai_retrospective
    from services.decision_service import get_decision as svc_get_decision

    # Sahiplik kontrolü
    decision = svc_get_decision(decision_id)
    if decision.get("user") != current_user.id:
        raise HTTPException(status_code=404, detail="Kaynak bulunamadı")

    result = svc_generate_ai_retrospective(decision_id)
    return result
