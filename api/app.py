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

import httpx
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

# Import error handlers
from api.exceptions import register_exception_handlers
from config import ALLOWED_HOSTS, ALLOWED_ORIGINS, DEBUG, POCKETBASE_URL

logger = logging.getLogger("futurewallet")

# Router'ları import et
from api.routers import auth, decisions, portfolio, simulation, transactions, web

# CurrentUser ve istemci IP çözümleme TEK kaynakta: api.dependencies / api.schemas (v8 P7)


# ---------------------------------------------------------------------------
# Scheduler yaşam döngüsü
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Uygulama başlatma/kapanma mantığı."""
    # v8 P7: APP_ENV gerçekten kullanılıyor — production'da güvenli cookie zorunlu
    from config import APP_ENV, COOKIE_SECURE

    if APP_ENV == "production" and not COOKIE_SECURE:
        raise RuntimeError(
            "APP_ENV=production iken COOKIE_SECURE=false olamaz; HTTPS + Secure cookie ayarlayın."
        )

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
            # CSP (v8 P7): UI yalnızca kendi origin'ine istek atar (app.js/login.js
            # /api/* ve /health); PB ve OpenRouter'a tarayıcıdan doğrudan gidilmez.
            csp = (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self'; "
                "font-src 'self'; "
                "object-src 'none'; "
                "connect-src 'self'; "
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

    # Health check endpoint (router'dan önce) — v8 P7: PB inceleme 2 sn timeout,
    # PB down ise 503 + degraded (Docker healthcheck buna güvenir)
    @app.get("/health")
    def health_check():
        """Sağlık kontrolü - PB /api/health 2 sn timeout ile yoklanır."""
        try:
            resp = httpx.get(
                f"{POCKETBASE_URL.rstrip('/')}/api/health",
                timeout=2.0,
            )
            pb_ok = resp.status_code == 200
        except Exception:
            pb_ok = False

        if pb_ok:
            return {"status": "ok", "pb": "ok"}
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "degraded", "pb": "down"},
        )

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


def reset_rate_limits() -> None:
    """Testler için tüm hız sınırlayıcıları sıfırla."""
    from services.rate_limit import reset_all_limiters

    reset_all_limiters()
