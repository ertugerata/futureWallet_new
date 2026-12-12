"""
Transactions Router – /api/transactions/*
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pocketbase import PocketBase

from api.dependencies import csrf_protect, get_current_user, get_pb_admin, get_pb_user
from api.schemas import CurrentUser, TransactionCreateRequest

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.get("")
async def list_transactions(
    limit: int = Query(100, ge=1, le=500),
    asset_symbol: str | None = Query(None),
    tx_type: str | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Kullanıcının işlem listesi (filtrelenmiş)."""
    from services.ledger_service import get_transactions as srv_get_transactions

    try:
        transactions = srv_get_transactions(
            user_id=current_user.id,
            limit=limit,
            asset_symbol=asset_symbol,
            tx_type=tx_type,
            start_date=start_date,
            end_date=end_date,
        )
        return transactions
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"İşlem listesi hatası: {e}") from e


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_protect)])
async def create_transaction(
    body: TransactionCreateRequest,
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Yeni bir işlem kaydı ekler (event log)."""
    from services.ledger_service import InsufficientBalanceError
    from services.ledger_service import add_transaction as srv_add_transaction

    try:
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
    except InsufficientBalanceError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"İşlem oluşturma hatası: {e}") from e


@router.get("/{transaction_id}")
async def get_transaction(
    transaction_id: str = Path(pattern=r"^[a-z0-9]{15}$"),
    pb: PocketBase = Depends(get_pb_user),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Tekil işlem kaydı (sahiplik kontrolü ile)."""
    from services.ledger_service import get_transactions as srv_get_transactions

    try:
        # Get user's transactions and find the specific one
        transactions = srv_get_transactions(user_id=current_user.id)
        for tx in transactions:
            if tx["id"] == transaction_id:
                return tx
        raise HTTPException(status_code=404, detail="İşlem bulunamadı")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"İşlem getirme hatası: {e}") from e


@router.delete(
    "/{transaction_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(csrf_protect)]
)
async def void_transaction(
    transaction_id: str = Path(pattern=r"^[a-z0-9]{15}$"),
    pb: PocketBase = Depends(get_pb_admin),
    current_user: CurrentUser = Depends(get_current_user),
):
    """İşlem kaydını voided yap (soft delete)."""
    from services.ledger_service import void_transaction as srv_void_transaction

    try:
        result = srv_void_transaction(
            user_id=current_user.id,
            transaction_id=transaction_id,
        )
        return result
    except PermissionError as e:
        raise HTTPException(status_code=404, detail="İşlem bulunamadı") from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"İşlem iptal hatası: {e}") from e
