"""Application exception types and a consistent error envelope.

User-facing errors never leak stack traces or internal details. Unexpected
errors are logged server-side and returned as a generic 500.
"""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for expected, user-safe application errors."""

    status_code: int = 400
    error_code: str = "app_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(AppError):
    status_code = 404
    error_code = "not_found"


class ValidationError(AppError):
    status_code = 422
    error_code = "validation_error"


class PermissionDeniedError(AppError):
    status_code = 403
    error_code = "permission_denied"


class AIProviderError(AppError):
    """Raised when the configured AI provider is unavailable or fails."""

    status_code = 503
    error_code = "ai_unavailable"


def error_envelope(error_code: str, message: str, details: dict | None = None) -> dict:
    body: dict[str, Any] = {"error": {"code": error_code, "message": message}}
    if details:
        body["error"]["details"] = details
    return body
