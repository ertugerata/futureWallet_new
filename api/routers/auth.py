"""
Auth Router – /api/auth/*
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pocketbase import PocketBase
from pocketbase.errors import ClientResponseError

from api.dependencies import get_current_user, get_pb_admin
from api.schemas import CurrentUser

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
async def login(
    response: Response,
    email: str,
    password: str,
    pb: PocketBase = Depends(get_pb_admin),
):
    """PB email/şifre ile giriş, HttpOnly cookie set eder."""
    try:
        auth_data = pb.collection("users").auth_with_password(email, password)
    except ClientResponseError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Geçersiz email veya şifre",
        ) from e

    # HttpOnly cookie set et
    cookie_secure = True  # production için True, development için False
    response.set_cookie(
        key="fw_session",
        value=auth_data.token,
        httponly=True,
        secure=cookie_secure,
        samesite="strict",
        max_age=60 * 60 * 24 * 30,  # 30 gün
        path="/",
    )

    return {
        "token": auth_data.token,
        "user": {
            "id": auth_data.record.id,
            "email": auth_data.record.email,
        },
    }


@router.post("/logout")
async def logout(response: Response):
    """Cookie'yi temizler."""
    response.delete_cookie(key="fw_session", path="/")
    return {"status": "logged_out"}


@router.get("/me")
async def get_me(current_user: CurrentUser = Depends(get_current_user)):
    """Mevcut kullanıcı bilgilerini döner."""
    return {
        "id": current_user.id,
        "email": current_user.email,
    }
