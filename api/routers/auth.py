"""
Auth Router – /api/auth/*
"""

from __future__ import annotations

import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from api.dependencies import csrf_protect, get_client_ip, get_current_user
from api.schemas import CurrentUser, LoginRequest
from config import COOKIE_SECURE, LOGIN_RATE_LIMIT_PER_MINUTE
from services.pb import new_anonymous_client

router = APIRouter(prefix="/api/auth", tags=["auth"])

# In-memory rate limiter for login attempts: {(ip, identity): [timestamps]}
_login_attempts: dict[tuple[str, str], list[float]] = defaultdict(list)


def _check_login_rate_limit(ip: str, identity: str) -> None:
    """Check login rate limit (per IP + identity per minute)."""
    now = time.time()
    key = (ip, identity.lower())
    # Clean old attempts (> 60 seconds)
    _login_attempts[key] = [ts for ts in _login_attempts[key] if now - ts < 60]
    if len(_login_attempts[key]) >= LOGIN_RATE_LIMIT_PER_MINUTE:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Çok fazla giriş denemesi. Lütfen bir dakika bekleyin.",
            headers={"Retry-After": "60"},
        )
    _login_attempts[key].append(now)


def _reset_login_rate_limit(ip: str, identity: str) -> None:
    """Reset login rate limit on successful login."""
    key = (ip, identity.lower())
    _login_attempts.pop(key, None)


def _cookie_name() -> str:
    """Cookie name: __Host-fw_session when Secure, fw_session when not."""
    return "__Host-fw_session" if COOKIE_SECURE else "fw_session"


def _cookie_attrs() -> dict:
    """Common cookie attributes."""
    return {
        "httponly": True,
        "secure": COOKIE_SECURE,
        "samesite": "strict",
        "path": "/",
    }


@router.post("/login", dependencies=[Depends(csrf_protect)])
async def login(
    request: Request,
    response: Response,
    body: LoginRequest,
):
    """PB email/şifre ile giriş, HttpOnly cookie set eder."""
    ip = get_client_ip(request)
    _check_login_rate_limit(ip, body.identity)

    # Use anonymous client for auth (doesn't pollute shared admin client)
    anon_client = new_anonymous_client()
    try:
        auth_data = anon_client.collection("users").auth_with_password(body.identity, body.password)
    except Exception as e:
        # Generic error message (no user enumeration)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Geçersiz kimlik bilgileri",
        ) from e

    _reset_login_rate_limit(ip, body.identity)

    # HttpOnly cookie set et
    cookie_max_age = min(
        60 * 60 * 24 * 30, getattr(auth_data.record, "token_exp", 0) - int(time.time())
    )
    if cookie_max_age <= 0:
        cookie_max_age = 60 * 60 * 24 * 30  # fallback 30 days

    response.set_cookie(
        key=_cookie_name(),
        value=auth_data.token,
        max_age=cookie_max_age,
        **_cookie_attrs(),
    )

    # No token in JSON response (Bearer clients get token directly from PB)
    return {
        "user": {
            "id": auth_data.record.id,
            "email": auth_data.record.email,
        },
    }


@router.post("/logout", dependencies=[Depends(csrf_protect)])
async def logout(response: Response):
    """Cookie'yi temizler."""
    response.delete_cookie(
        key=_cookie_name(), path="/", secure=COOKIE_SECURE, httponly=True, samesite="strict"
    )
    return {"status": "logged_out"}


@router.get("/me")
async def get_me(current_user: CurrentUser = Depends(get_current_user)):
    """Mevcut kullanıcı bilgilerini döner."""
    return {
        "id": current_user.id,
        "email": current_user.email,
    }
