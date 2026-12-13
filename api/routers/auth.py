"""
Auth Router – /api/auth/*
"""

from __future__ import annotations

import base64
import json
import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from api.dependencies import csrf_protect, get_client_ip, get_current_user
from api.schemas import CurrentUser, LoginRequest
from config import ALLOWED_ORIGINS, LOGIN_RATE_LIMIT_PER_MINUTE
from services.auth_cookie import (
    delete_session_cookie_attrs,
    session_cookie_attrs,
    session_cookie_name,
)
from services.pb import new_anonymous_client


def _jwt_exp_timestamp(token: str) -> int | None:
    """Extract exp claim from JWT token (base64 payload, no verification)."""
    try:
        # JWT format: header.payload.signature
        parts = token.split(".")
        if len(parts) != 3:
            return None
        payload = parts[1]
        # Add padding if needed
        padding = "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload + padding)
        claims = json.loads(decoded)
        exp = claims.get("exp")
        if isinstance(exp, int):
            return exp
    except Exception:
        pass
    return None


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


@router.post("/login")
async def login(
    request: Request,
    response: Response,
    body: LoginRequest,
):
    """PB email/şifre ile giriş, HttpOnly cookie set eder."""
    # CSRF: login uses Origin/Referer check (no cookie yet), no X-Requested-With required
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    request_host = request.headers.get("host", "")
    request_scheme = request.url.scheme
    request_origin = f"{request_scheme}://{request_host}"

    # Allow same-origin or configured ALLOWED_ORIGINS
    allowed_origins = {o.strip() for o in ALLOWED_ORIGINS.split(",") if o.strip()}
    origin_ok = False
    if origin:
        if allowed_origins:
            # Exact match against ALLOWED_ORIGINS
            for allowed in allowed_origins:
                if origin == allowed:
                    origin_ok = True
                    break
        # Same-origin check
        elif origin == request_origin:
            origin_ok = True
    elif referer:
        if referer.startswith(request_origin):
            origin_ok = True

    if not origin_ok:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF koruması: geçersiz Origin/Referer",
        )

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

    # HttpOnly cookie set et - use JWT exp claim for max_age
    exp_ts = _jwt_exp_timestamp(auth_data.token)
    now = int(time.time())
    if exp_ts and exp_ts > now:
        cookie_max_age = min(60 * 60 * 24 * 30, exp_ts - now)
    else:
        cookie_max_age = 60 * 60 * 24 * 30  # fallback 30 days

    response.set_cookie(
        key=session_cookie_name(),
        value=auth_data.token,
        max_age=cookie_max_age,
        **session_cookie_attrs(),
    )

    # No token in JSON response (Bearer clients get token directly from PB)
    return {
        "user": {
            "id": auth_data.record.id,
            "email": auth_data.record.email,
        },
    }


@router.post("/logout", dependencies=[Depends(csrf_protect)])
async def logout(request: Request, response: Response):
    """Cookie'yi temizler."""
    # Invalidate token cache
    from api.dependencies import _token_user_cache

    token = request.cookies.get(session_cookie_name())
    if token:
        _token_user_cache.delete(token)

    response.delete_cookie(key=session_cookie_name(), **delete_session_cookie_attrs())
    return {"status": "logged_out"}


@router.get("/me")
async def get_me(current_user: CurrentUser = Depends(get_current_user)):
    """Mevcut kullanıcı bilgilerini döner."""
    return {
        "id": current_user.id,
        "email": current_user.email,
    }
