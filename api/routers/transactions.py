"""
Transactions Router – /api/transactions/*
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pocketbase import PocketBase

from api.dependencies import csrf_protect, get_current_user, get_pb_admin, get_pb_user
from api.schemas import (
    PB_ID_PATTERN,
    SYMBOL_PATTERN,
    CurrentUser,
    TransactionCreateRequest,
    TxType,
)

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.get("")
def list_transactions(
    limit: int = Query(100, ge=1, le=500),
    asset_symbol: str | None = Query(None, pattern=SYMBOL_PATTERN),
    tx_type: TxType | None = Query(None),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kullanıcının işlem listesi (v8 P6: tipli filtreler — bozuk tarih/geçersiz tip 422)."""
    from services.ledger_service import get_transactions as srv_get_transactions

    transactions = srv_get_transactions(
        user_id=current_user.id,
        limit=limit,
        asset_symbol=asset_symbol,
        tx_type=tx_type,
        start_date=start_date.isoformat() if start_date else None,
        end_date=end_date.isoformat() if end_date else None,
    )
    return transactions


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
def create_transaction(
    body: TransactionCreateRequest,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Yeni bir işlem kaydı ekler (event log)."""
    from services.ledger_service import add_transaction as srv_add_transaction

    result = srv_add_transaction(
        user_id=current_user.id,
        asset_symbol=body.asset_symbol.upper(),
        tx_type=body.tx_type,
        quantity=body.quantity,
        price=body.price,
        fee=body.fee,
        timestamp=body.timestamp,
    )
    return result


@router.get("/{transaction_id}")
def get_transaction(
    transaction_id: str = Path(pattern=PB_ID_PATTERN),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Tekil işlem kaydı (sahiplik kontrolü ile)."""
    from services.ledger_service import get_transactions as srv_get_transactions

    transactions = srv_get_transactions(user_id=current_user.id)
    for tx in transactions:
        if tx["id"] == transaction_id:
            return tx
    raise HTTPException(status_code=404, detail="İşlem bulunamadı")


@router.delete(
    "/{transaction_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(csrf_protect)]
)
def void_transaction(
    transaction_id: str = Path(pattern=PB_ID_PATTERN),
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """İşlem kaydını voided yap (soft delete)."""
    from services.ledger_service import void_transaction as srv_void_transaction

    result = srv_void_transaction(
        user_id=current_user.id,
        transaction_id=transaction_id,
    )
    return result
