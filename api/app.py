"""
FutureWallet - FastAPI Uygulama Çekirdeği (Modüler Yapı)
==========================================================
Endpoint'ler router'lara ayrılmıştır:
  /api/auth/*           → auth router
  /api/transactions/*   → transactions router
  /api/decisions/*      → decisions router
  /api/portfolio/*      → portfolio router
  /api/simulation/*     → simulation router
  /api/counterfactual/* → counterfactual router (simulation içinde)
  /web/*                → web router
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

# Import error handlers
from api.exceptions import register_exception_handlers
from config import (
    ALLOWED_HOSTS,
    ALLOWED_ORIGINS,
    DEBUG,
    TRUSTED_PROXIES,
)
from services.pb import get_admin_client

logger = logging.getLogger("futurewallet")

# Router'ları import et
from api.routers import auth, decisions, portfolio, simulation, transactions, web

# ---------------------------------------------------------------------------
# Auth bağımlılığı: PB JWT — API_TOKEN / X-User-ID yok
# ---------------------------------------------------------------------------


@dataclass
class CurrentUser:
    """Doğrulanmış PB kullanıcısı: id, e-posta, JWT ve kullanıcı bazlı PB istemcisi."""

    id: str
    email: str
    token: str
    pb: object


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
    xff = request.headers.get("x-forwarded-for")
    client_host = request.client.host if request.client else ""
    if xff and _is_trusted_proxy(client_host):
        ips = [ip.strip() for ip in xff.split(",")]
        for ip in reversed(ips):
            if not _is_trusted_proxy(ip):
                return ip
    return client_host or "unknown"


# ---------------------------------------------------------------------------
# Scheduler yaşam döngüsü
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Uygulama başlatma/kapanma mantığı."""
    # PB koleksiyonlarını doğrula/oluştur
    from services.pb import verify_collections

    verify_collections()

    # Scheduler başlat (Prompt 10: çoklu worker koruması)
    from config import ENABLE_SCHEDULER, SCHEDULER_LEADER, WEB_CONCURRENCY

    if ENABLE_SCHEDULER:
        from services.scheduler import start_scheduler

        if WEB_CONCURRENCY > 1 and not SCHEDULER_LEADER:
            logger.warning(
                "WEB_CONCURRENCY>1 ama SCHEDULER_LEADER ayarlanmamış; scheduler başlatılmıyor."
            )
        else:
            start_scheduler()
            logger.info("APScheduler başlatıldı")

    yield

    # Kapanış: scheduler durdur
    from services.scheduler import shutdown_scheduler

    shutdown_scheduler()
    logger.info("Uygulama kapanıyor, scheduler durduruldu")


# ---------------------------------------------------------------------------
# FastAPI Uygulama Fabrikası
# ---------------------------------------------------------------------------


def create_app() -> FastAPI:
    """FastAPI uygulamasını oluştur ve yapılandır."""
    app = FastAPI(
        title="FutureWallet API",
        description="Yatırım Karar Destek Paneli - PocketBase + FastAPI + OpenRouter",
        version="2.0",
        lifespan=lifespan,
        docs_url="/docs" if DEBUG else None,
        redoc_url="/redoc" if DEBUG else None,
    )

    # Static files (web_app/static)
    from pathlib import Path

    from fastapi.staticfiles import StaticFiles

    STATIC_DIR = Path(__file__).resolve().parent.parent / "web_app" / "static"
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # State'e PB base URL'i ekle (web router'lar için)
    from config import pb_browser_url

    app.state.pb_base = pb_browser_url()

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in ALLOWED_ORIGINS.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # TrustedHost
    if ALLOWED_HOSTS:
        from starlette.middleware.trustedhost import TrustedHostMiddleware

        app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS.split(","))

    # Güvenlik header middleware
    class SecurityHeadersMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            response = await call_next(request)
            # CSP - PB origin'i tarayıcı erişilebilir URL'sinden al
            from config import pb_browser_url

            pb_origin = pb_browser_url()
            csp = (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self'; "
                "font-src 'self'; "
                "object-src 'none'; "
                f"connect-src 'self' {pb_origin} https://openrouter.ai; "
                "frame-ancestors 'none'; "
                "form-action 'self'; "
                "base-uri 'none';"
            )
            response.headers["Content-Security-Policy"] = csp
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            if not DEBUG:
                response.headers["Strict-Transport-Security"] = (
                    "max-age=31536000; includeSubDomains"
                )
            if request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-store"
            return response

    app.add_middleware(SecurityHeadersMiddleware)

    # Rate limit header middleware (opsiyonel)
    class RateLimitHeadersMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            response = await call_next(request)
            return response

    app.add_middleware(RateLimitHeadersMiddleware)

    # Body size limit middleware (413 for large payloads) - ASGI level
    class BodySizeLimitMiddleware(BaseHTTPMiddleware):
        """Middleware that enforces max body size by wrapping receive().

        Counts bytes as they stream in, works for both Content-Length and
        chunked transfer encoding. Rejects early when limit exceeded.
        """

        def __init__(self, app, max_bytes: int = 64 * 1024):
            super().__init__(app)
            self.max_bytes = max_bytes

        async def dispatch(self, request: Request, call_next):
            # Only check body size for methods that typically have a body
            if request.method not in ("POST", "PUT", "PATCH"):
                return await call_next(request)

            # Check Content-Length header first (fast path)
            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > self.max_bytes:
                        from fastapi.responses import JSONResponse

                        return JSONResponse(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            content={"detail": "İstek gövdesi çok büyük"},
                        )
                except ValueError:
                    pass  # Invalid header, let streaming handle it

            # Wrap request._receive to count streaming bytes
            original_receive = request._receive
            bytes_received = 0

            async def receive_wrapper():
                nonlocal bytes_received
                message = await original_receive()
                if message["type"] == "http.request":
                    body = message.get("body", b"")
                    bytes_received += len(body)
                    if bytes_received > self.max_bytes:
                        from fastapi.responses import JSONResponse

                        response = JSONResponse(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            content={"detail": "İstek gövdesi çok büyük"},
                        )
                        # Store response on request state so it can be returned
                        request.state._body_limit_exceeded_response = response
                        # Return empty body to signal end
                        return {"type": "http.request", "body": b"", "more_body": False}
                return message

            request._receive = receive_wrapper
            response = await call_next(request)

            # Check if we set a 413 response
            if hasattr(request.state, "_body_limit_exceeded_response"):
                return request.state._body_limit_exceeded_response

            return response

    app.add_middleware(BodySizeLimitMiddleware)

    # Health check endpoint (router'dan önce)
    @app.get("/health")
    def health_check():
        """Sağlık kontrolü - PB bağlantı testi."""
        try:
            admin = get_admin_client()
            admin.collection("users").get_full_list(query_params={"perPage": 1})
            pb_status = "ok"
        except Exception:
            pb_status = "down"

        return {"status": "ok", "pb": pb_status}

    # Register centralized exception handlers
    register_exception_handlers(app)

    # Router'ları kaydet
    app.include_router(auth.router)
    app.include_router(transactions.router)
    app.include_router(decisions.router)
    app.include_router(portfolio.router)
    app.include_router(simulation.router)
    app.include_router(simulation.counterfactual_router)
    app.include_router(web.router)

    return app


# Uygulama instance'ı
app = create_app()


# ---------------------------------------------------------------------------
# Geriye dönük uyumluluk (testler için)
# ---------------------------------------------------------------------------

from services.ai_service import (
    _ai_rate_limits,
)
from services.ai_service import generate_risk_narrative as srv_generate_risk_narrative  # noqa: F401


def reset_rate_limits() -> None:
    """Testler için AI hız sınırlarını sıfırla."""
    from services.ai_service import reset_ai_rate_limits

    reset_ai_rate_limits()


# Eski rétro rate limit yapısı (testler için) - dict[(user_id, decision_id)] = {"count", "reset_at"}
_RETRO_RATE_LIMITS: dict[tuple[str, str], dict] = {}


def _prune_rate_limits(now: float | None = None) -> None:
    """Süresi dolmuş rate limit anahtarlarını temizle (eski rétro yapı)."""
    import time

    now_ts = int(time.time()) if now is None else int(now)
    for k, entry in list(_RETRO_RATE_LIMITS.items()):
        if now_ts >= entry.get("reset_at", 0):
            _RETRO_RATE_LIMITS.pop(k, None)


# Eski isimler için alias (ai_service kullanımı)
_RETRO_RATE_LIMITS_ALIAS = _ai_rate_limits


def _prune_rate_limits_ai(now: float | None = None) -> None:
    """AI rate limit temizleme (services.ai_service._prune_rate_limits)."""
    from services.ai_service import _prune_rate_limits as _svc_prune

    _svc_prune(now=now)


# Scheduler erişimi (testler için) - dynamic property
class _SchedulerProxy:
    def __getattr__(self, name):
        from services.scheduler import get_scheduler

        scheduler = get_scheduler()
        if scheduler is None:
            raise AttributeError(f"Scheduler not started: {name}")
        return getattr(scheduler, name)


_scheduler = _SchedulerProxy()
