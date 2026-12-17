"""Application error hierarchy.

Business code raises these errors; it never builds HTTP responses itself. The API layer maps each
``ErrorKind`` to an HTTP status in one place (``app/api/exception_handlers.py``), and workers use
``retryable`` to decide whether to retry. This keeps the business layer independent of HTTP.

Every error has a stable machine-readable ``code`` (for clients) and a user-safe ``message``.
Never put secrets, tokens, SQL, or raw provider errors into ``message`` or ``details``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, ClassVar


class ErrorKind(StrEnum):
    VALIDATION = "validation"
    AUTHENTICATION = "authentication"
    PERMISSION = "permission"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    RATE_LIMITED = "rate_limited"
    TOO_LARGE = "too_large"
    UNAVAILABLE = "unavailable"
    INTERNAL = "internal"


class AppError(Exception):
    """Base class for all expected application errors."""

    kind: ClassVar[ErrorKind] = ErrorKind.INTERNAL
    code: ClassVar[str] = "INTERNAL_ERROR"
    default_message: ClassVar[str] = "An unexpected error occurred."
    retryable: ClassVar[bool] = False

    def __init__(self, message: str | None = None, *, details: dict[str, Any] | None = None):
        self.message = message or self.default_message
        self.details: dict[str, Any] = details or {}
        super().__init__(self.message)


class ValidationFailedError(AppError):
    kind = ErrorKind.VALIDATION
    code = "VALIDATION_ERROR"
    default_message = "The request is not valid."


class AuthenticationRequiredError(AppError):
    kind = ErrorKind.AUTHENTICATION
    code = "AUTHENTICATION_REQUIRED"
    default_message = "Authentication is required."


class PermissionDeniedError(AppError):
    kind = ErrorKind.PERMISSION
    code = "PERMISSION_DENIED"
    default_message = "You do not have permission to perform this action."


class NotFoundError(AppError):
    kind = ErrorKind.NOT_FOUND
    code = "NOT_FOUND"
    default_message = "The requested resource was not found."


class ConflictError(AppError):
    kind = ErrorKind.CONFLICT
    code = "CONFLICT"
    default_message = "The request conflicts with the current state of the resource."


class IdempotencyKeyReusedError(ConflictError):
    code = "IDEMPOTENCY_KEY_REUSED"
    default_message = "This Idempotency-Key was already used with a different request."


class IdempotencyRequestInProgressError(ConflictError):
    code = "IDEMPOTENCY_REQUEST_IN_PROGRESS"
    default_message = "A request with this Idempotency-Key is still being processed."


class PayloadTooLargeError(AppError):
    """The request body (an uploaded file) is bigger than allowed. Becomes HTTP 413."""

    kind = ErrorKind.TOO_LARGE
    code = "PAYLOAD_TOO_LARGE"
    default_message = "The uploaded content is too large."


class RateLimitedError(AppError):
    """Too many attempts (login, password reset, MFA). ``retry_after_seconds`` becomes a header."""

    kind = ErrorKind.RATE_LIMITED
    code = "RATE_LIMITED"
    default_message = "Too many attempts. Please wait and try again."

    def __init__(self, retry_after_seconds: int, message: str | None = None) -> None:
        super().__init__(message, details={"retry_after_seconds": retry_after_seconds})
        self.retry_after_seconds = retry_after_seconds


class TenantMismatchError(AppError):
    """Raised when code tries to write a record into a different tenant. Always a bug."""

    kind = ErrorKind.INTERNAL
    code = "TENANT_MISMATCH"


class TransientError(AppError):
    """A temporary failure (network blip, lock timeout). Safe for a worker to retry."""

    kind = ErrorKind.UNAVAILABLE
    code = "TEMPORARILY_UNAVAILABLE"
    default_message = "The service is temporarily unavailable. Please retry."
    retryable = True
