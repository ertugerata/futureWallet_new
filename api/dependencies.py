"""
FutureWallet – FastAPI Bağımlılıkları
=====================================
Auth, rate-limit ve ortak bağımlılıklar.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

from fastapi import Depends, HTTPException, Path, Request, status
from pocketbase import PocketBase

from config import (
    ALLOWED_ORIGINS,
    COOKIE_SECURE,
    TRUSTED_PROXIES,
)
from services.ai_service import _check_ai_rate_limit
from services.pb import get_admin_client

logger = logging.getLogger("futurewallet")


@dataclass
class CurrentUser:
    """Doğrulanmış PB kullanıcısı: id, e-posta, JWT ve kullanıcı bazlı PB istemcisi."""

    id: str
    email: str
    token: str
    pb: Any


# ---------------------------------------------------------------------------
# Proxy güvenliği: istemci IP çözümleme (Prompt 3)
# ---------------------------------------------------------------------------

_TRUSTED_PROXY_SET: set[str] | None = None


def _get_trusted_proxies() -> set[str]:
    """TRUSTED_PROXIES env'ini parse edip set olarak döndürür (cache'li)."""
    global _TRUSTED_PROXY_SET
    if _TRUSTED_PROXY_SET is not None:
        return _TRUSTED_PROXY_SET
    raw = TRUSTED_PROXIES.strip()
    if not raw:
        _TRUSTED_PROXY_SET = set()
    else:
        _TRUSTED_PROXY_SET = {p.strip() for p in raw.split(",") if p.strip()}
    return _TRUSTED_PROXY_SET


def _is_trusted_proxy(ip: str) -> bool:
    """IP'nin güvenilen proxy listesinde olup olmadığını kontrol eder (CIDR destekli basit)."""
    trusted = _get_trusted_proxies()
    if not trusted:
        return False
    if ip in trusted:
        return True
    # Basit CIDR desteği: 10.0.0.0/8 gibi
    for t in trusted:
        if "/" in t:
            try:
                from ipaddress import ip_address, ip_network

                if ip_address(ip) in ip_network(t, strict=False):
                    return True
            except Exception:
                pass
    return False


def get_client_ip(request: Request) -> str:
    """İstemci IP'sini güvenilir proxy arkasında çöz."""
    # X-Forwarded-For header'ı varsa ve güvenilir proxy'den geliyorsa kullan
    xff = request.headers.get("x-forwarded-for")
    if xff and _is_trusted_proxy(request.client.host if request.client else ""):
        # X-Forwarded-For: client, proxy1, proxy2... → en sağdaki güvenilir OLMAYAN IP'yi al
        ips = [ip.strip() for ip in xff.split(",")]
        # Sağdan sola doğru ilk güvenilir olmayan IP'yi bul
        for ip in reversed(ips):
            if not _is_trusted_proxy(ip):
                return ip
    # Fallback: doğrudan client IP
    return request.client.host if request.client else "unknown"


def _extract_token_from_request(request: Request) -> str | None:
    """Request'ten token çıkar (Bearer header veya fw_session cookie)."""
    # 1. Authorization: Bearer <token>
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()

    # 2. fw_session cookie
    cookie_token = request.cookies.get("fw_session")
    if cookie_token:
        return cookie_token

    return None


def get_current_user_hybrid(request: Request) -> dict | None:
    """Hibrit auth: Bearer token (API) VEYA HttpOnly cookie (Web UI).

    Returns:
        dict with keys: id, email, token, pb (user-specific PB client)
        veya None eğer auth başarısız.
    """
    from services.pb import get_user_client

    token = _extract_token_from_request(request)
    if not token:
        return None

    try:
        # User-specific PB client oluştur ve token ile doğrula
        user_pb = get_user_client(token)

        # Token'ı server ile doğrula ve user record al
        auth_data = user_pb.collection("users").auth_refresh()
        if not auth_data or not auth_data.record:
            return None

        # auth_refresh başarılı olursa user_pb.auth_store zaten güncellenmiş olur
        return {
            "id": auth_data.record.id,
            "email": auth_data.record.email,
            "token": auth_data.token,
            "pb": user_pb,
        }
    except Exception:
        return None


def get_current_user(request: Request) -> CurrentUser:
    """Hibrit auth: Bearer token (API) VEYA HttpOnly cookie (Web UI)."""
    user = get_current_user_hybrid(request)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Geçersiz veya eksik kimlik doğrulama",
        )
    return CurrentUser(
        id=user["id"],
        email=user.get("email", ""),
        token=user.get("token", ""),
        pb=user.get("pb"),
    )


def get_optional_current_user(request: Request) -> Optional[CurrentUser]:
    """Opsiyonel auth: kullanıcı yoksa None döner."""
    user = get_current_user_hybrid(request)
    if user is None:
        return None
    return CurrentUser(
        id=user["id"],
        email=user.get("email", ""),
        token=user.get("token", ""),
        pb=user.get("pb"),
    )


def check_ai_rate_limit_dependency(user: CurrentUser = Depends(get_current_user)) -> None:
    """AI endpoint'leri için hız sınırı kontrolü."""
    allowed, retry_after = _check_ai_rate_limit(user.id, "retrospective")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI hız sınırı aşıldı",
            headers={"Retry-After": str(retry_after or 60)},
        )


def check_retrospective_rate_limit_dependency(
    decision_id: str = Path(...),
    user: CurrentUser = Depends(get_current_user),
) -> None:
    """Retrospektif endpoint'i için hız sınırı kontrolü (decision_id bazlı, 1 dk 1 istek)."""
    from services.ai_service import _check_retrospective_rate_limit

    allowed, retry_after = _check_retrospective_rate_limit(user.id, decision_id)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI hız sınırı aşıldı",
            headers={"Retry-After": str(retry_after or 60)},
        )


def check_narrative_rate_limit_dependency(user: CurrentUser = Depends(get_current_user)) -> None:
    """Narrative endpoint'i için hız sınırı kontrolü."""
    allowed, retry_after = _check_ai_rate_limit(user.id, "narrative")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI hız sınırı aşıldı",
            headers={"Retry-After": str(retry_after or 60)},
        )


def check_value_series_rate_limit_dependency(user: CurrentUser = Depends(get_current_user)) -> None:
    """Value-series endpoint'i için hız sınırı kontrolü."""
    allowed, retry_after = _check_ai_rate_limit(user.id, "value_series")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Value-series hız sınırı aşıldı",
            headers={"Retry-After": str(retry_after or 60)},
        )


def _parse_origin(origin: str) -> tuple[str, str, int | None] | None:
    """Parse origin into (scheme, host, port) for exact matching."""
    try:
        from urllib.parse import urlparse

        parsed = urlparse(origin)
        if not parsed.scheme or not parsed.netloc:
            return None
        host = parsed.hostname or ""
        port = parsed.port
        return (parsed.scheme.lower(), host.lower(), port)
    except Exception:
        return None


def _origin_allowed(origin: str, allowed_origins: set[str]) -> bool:
    """Check if origin exactly matches one of the allowed origins (scheme, host, port)."""
    parsed = _parse_origin(origin)
    if parsed is None:
        return False
    for allowed in allowed_origins:
        allowed_parsed = _parse_origin(allowed)
        if allowed_parsed and allowed_parsed == parsed:
            return True
    return False


def csrf_protect(request: Request) -> None:
    """CSRF protection for cookie-based authentication on unsafe methods.

    Rules:
    - Only applies to unsafe methods (POST, PUT, PATCH, DELETE)
    - Only applies when authentication is via cookie (no Bearer token)
    - Requires exact Origin match with ALLOWED_ORIGINS (scheme, host, port)
    - If no Origin, checks Referer with exact match
    - Also requires X-Requested-With: XMLHttpRequest header (defense in depth)
    - Bearer token requests are exempt
    """
    # Only protect unsafe methods
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return

    # Exempt Bearer token authentication
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return

    # Check for cookie-based auth (fw_session or __Host-fw_session)
    cookie_name = "__Host-fw_session" if COOKIE_SECURE else "fw_session"
    cookie_token = request.cookies.get(cookie_name)
    if not cookie_token:
        # No cookie auth, skip CSRF (might be unauthenticated endpoint)
        return

    # Cookie-based auth: enforce CSRF
    allowed_origins = {o.strip() for o in ALLOWED_ORIGINS.split(",") if o.strip()}
    if not allowed_origins:
        # No allowed origins configured, deny all cookie-based unsafe requests
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF koruması: ALLOWED_ORIGINS yapılandırılmamış",
        )

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    x_requested_with = request.headers.get("x-requested-with")

    # Require X-Requested-With: XMLHttpRequest (defense in depth)
    if x_requested_with != "XMLHttpRequest":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF koruması: X-Requested-With başlığı eksik",
        )

    # Check Origin first (exact match)
    if origin:
        if not _origin_allowed(origin, allowed_origins):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF koruması: geçersiz Origin",
            )
        return

    # No Origin, check Referer (exact match)
    if referer:
        if not _origin_allowed(referer, allowed_origins):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF koruması: geçersiz Referer",
            )
        return

    # No Origin and no Referer
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="CSRF koruması: Origin/Referer başlığı eksik",
    )


def get_pb_admin() -> PocketBase:
    """Admin yetkili PocketBase istemcisi (yazma işlemleri için)."""
    return get_admin_client()


def get_pb_user(user: CurrentUser = Depends(get_current_user)) -> PocketBase:
    """Kullanıcı yetkili PocketBase istemcisi (okuma işlemleri için)."""
    return user.pb
