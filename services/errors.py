"""
Service Layer Errors (Prompt 4)
=============================
Typed exceptions for service layer to replace bare Exception catches.
"""

from __future__ import annotations


class ServiceError(Exception):
    """Base service error."""

    def __init__(self, message: str, *, original: Exception | None = None):
        super().__init__(message)
        self.original = original


class NotFoundError(ServiceError):
    """Resource not found (maps to HTTP 404)."""

    pass


class ForbiddenError(ServiceError):
    """Access denied / ownership violation (maps to HTTP 404 to avoid enumeration)."""

    pass


class ValidationFailed(ServiceError):
    """Input validation failed (maps to HTTP 422)."""

    pass


class ConflictError(ServiceError):
    """Resource conflict (maps to HTTP 409)."""

    pass


class InsufficientBalanceError(ConflictError):
    """Insufficient balance for operation (maps to HTTP 409)."""

    pass


class UpstreamUnavailable(ServiceError):
    """Upstream service unavailable (maps to HTTP 503)."""

    pass


class AIUnavailableError(UpstreamUnavailable):
    """AI service unavailable (maps to HTTP 503)."""

    pass


class AIGenerationError(ServiceError):
    """AI generation failed (maps to HTTP 503)."""

    pass


class PocketBaseUnavailableError(UpstreamUnavailable):
    """PocketBase unavailable (maps to HTTP 503)."""

    pass


class PocketBaseAuthError(ServiceError):
    """PocketBase auth error (maps to HTTP 401/403)."""

    pass
