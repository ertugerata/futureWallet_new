"""
API Error Handlers (Prompt 4)
=============================
Centralized exception handlers for FastAPI.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from httpx import ConnectError, ReadTimeout, TimeoutException
from pocketbase.errors import ClientResponseError

from services.errors import (
    AIGenerationError,
    AIUnavailableError,
    ConflictError,
    ForbiddenError,
    InsufficientBalanceError,
    NotFoundError,
    PocketBaseAuthError,
    PocketBaseUnavailableError,
    ValidationFailed,
)

logger = logging.getLogger("futurewallet.errors")


def _request_id(request: Request) -> str:
    """Get or generate request ID for tracing."""
    return getattr(request.state, "request_id", str(uuid.uuid4())[:8])


def _error_response(
    request: Request,
    status_code: int,
    detail: str,
    *,
    error_code: str | None = None,
) -> JSONResponse:
    """Standard error response format."""
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": detail,
            "request_id": _request_id(request),
            **({"error_code": error_code} if error_code else {}),
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all exception handlers on the FastAPI app."""

    @app.exception_handler(NotFoundError)
    async def not_found_handler(request: Request, exc: NotFoundError):
        logger.warning("NotFound: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request, status.HTTP_404_NOT_FOUND, "Kaynak bulunamadı", error_code="NOT_FOUND"
        )

    @app.exception_handler(ForbiddenError)
    async def forbidden_handler(request: Request, exc: ForbiddenError):
        logger.warning("Forbidden: %s (request_id=%s)", exc, _request_id(request))
        # Return 404 to avoid resource enumeration
        return _error_response(
            request, status.HTTP_404_NOT_FOUND, "Kaynak bulunamadı", error_code="NOT_FOUND"
        )

    @app.exception_handler(ValidationFailed)
    async def validation_failed_handler(request: Request, exc: ValidationFailed):
        logger.warning("ValidationFailed: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request, status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc), error_code="VALIDATION_ERROR"
        )

    @app.exception_handler(ConflictError)
    async def conflict_handler(request: Request, exc: ConflictError):
        logger.warning("Conflict: %s (request_id=%s)", exc, _request_id(request))
        detail = str(exc) if str(exc) else "Kaynak çakışması"
        return _error_response(request, status.HTTP_409_CONFLICT, detail, error_code="CONFLICT")

    @app.exception_handler(InsufficientBalanceError)
    async def insufficient_balance_handler(request: Request, exc: InsufficientBalanceError):
        logger.warning("InsufficientBalance: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request, status.HTTP_409_CONFLICT, str(exc), error_code="INSUFFICIENT_BALANCE"
        )

    @app.exception_handler(PocketBaseUnavailableError)
    async def pb_unavailable_handler(request: Request, exc: PocketBaseUnavailableError):
        logger.error("PocketBaseUnavailable: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Veri servisi geçici olarak kullanılamıyor",
            error_code="SERVICE_UNAVAILABLE",
        )

    @app.exception_handler(PocketBaseAuthError)
    async def pb_auth_handler(request: Request, exc: PocketBaseAuthError):
        logger.warning("PocketBaseAuthError: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request,
            status.HTTP_401_UNAUTHORIZED,
            "Kimlik doğrulama hatası",
            error_code="AUTH_ERROR",
        )

    @app.exception_handler(AIUnavailableError)
    async def ai_unavailable_handler(request: Request, exc: AIUnavailableError):
        logger.error("AIUnavailable: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "AI servisi geçici olarak kullanılamıyor",
            error_code="AI_UNAVAILABLE",
        )

    @app.exception_handler(AIGenerationError)
    async def ai_generation_handler(request: Request, exc: AIGenerationError):
        logger.error("AIGenerationError: %s (request_id=%s)", exc, _request_id(request))
        # Use public_message if available, otherwise default
        public_msg = getattr(exc, "public_message", "AI yanıt oluşturulamadı")
        # Sanitize: never leak provider details, API keys, or internal error text
        sanitized = "AI sağlayıcısı geçici olarak yanıt vermedi"
        if (
            public_msg
            and "OpenRouter" not in public_msg
            and "secret" not in public_msg.lower()
            and "sk-or" not in public_msg.lower()
        ):
            sanitized = public_msg
        return _error_response(
            request,
            status.HTTP_502_BAD_GATEWAY,
            sanitized,
            error_code="AI_GENERATION_ERROR",
        )

    # httpx network errors
    @app.exception_handler(ConnectError)
    async def connect_error_handler(request: Request, exc: ConnectError):
        logger.error("ConnectError: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Bağlantı hatası",
            error_code="CONNECTION_ERROR",
        )

    @app.exception_handler(TimeoutException)
    async def timeout_handler(request: Request, exc: TimeoutException):
        logger.error("TimeoutException: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request, status.HTTP_503_SERVICE_UNAVAILABLE, "Zaman aşımı", error_code="TIMEOUT"
        )

    @app.exception_handler(ReadTimeout)
    async def read_timeout_handler(request: Request, exc: ReadTimeout):
        logger.error("ReadTimeout: %s (request_id=%s)", exc, _request_id(request))
        return _error_response(
            request, status.HTTP_503_SERVICE_UNAVAILABLE, "Okuma zaman aşımı", error_code="TIMEOUT"
        )

    # PocketBase ClientResponseError
    @app.exception_handler(ClientResponseError)
    async def client_response_error_handler(request: Request, exc: ClientResponseError):
        logger.error(
            "ClientResponseError: status=%s (request_id=%s)", exc.status, _request_id(request)
        )
        if exc.status == 401:
            return _error_response(
                request,
                status.HTTP_401_UNAUTHORIZED,
                "Kimlik doğrulama hatası",
                error_code="AUTH_ERROR",
            )
        if exc.status == 403:
            return _error_response(
                request, status.HTTP_404_NOT_FOUND, "Kaynak bulunamadı", error_code="NOT_FOUND"
            )
        if exc.status == 404:
            return _error_response(
                request, status.HTTP_404_NOT_FOUND, "Kaynak bulunamadı", error_code="NOT_FOUND"
            )
        if exc.status >= 500:
            return _error_response(
                request,
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Veri servisi geçici olarak kullanılamıyor",
                error_code="SERVICE_UNAVAILABLE",
            )
        return _error_response(
            request, status.HTTP_400_BAD_REQUEST, "Geçersiz istek", error_code="BAD_REQUEST"
        )

    # Generic fallback - MUST be last
    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled exception (request_id=%s): %s", _request_id(request), exc)
        return _error_response(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "İç sunucu hatası",
            error_code="INTERNAL_ERROR",
        )
