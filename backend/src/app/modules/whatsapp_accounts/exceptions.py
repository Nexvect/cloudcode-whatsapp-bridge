from __future__ import annotations

from app.core.errors import AppError, ConflictError, ErrorKind, NotFoundError, ValidationFailedError


class ConnectionNotFoundError(NotFoundError):
    code = "WHATSAPP_CONNECTION_NOT_FOUND"
    default_message = "WhatsApp connection not found."


class OnboardingSessionNotFoundError(NotFoundError):
    code = "ONBOARDING_SESSION_NOT_FOUND"
    default_message = "This connection attempt was not found."


class OnboardingSessionInvalidError(ValidationFailedError):
    """Wrong ``state`` nonce, expired, or already used. Start a new attempt."""

    code = "ONBOARDING_SESSION_INVALID"
    default_message = "This connection attempt has expired or is not valid. Please start again."


class MessagingAccountNotFoundError(NotFoundError):
    code = "MESSAGING_ACCOUNT_NOT_FOUND"
    default_message = "WhatsApp Business Account not found."


class PhoneNumberNotFoundError(NotFoundError):
    code = "PHONE_NUMBER_NOT_FOUND"
    default_message = "Phone number not found."


class CredentialMissingError(AppError):
    kind = ErrorKind.CONFLICT
    code = "META_CREDENTIAL_MISSING"
    default_message = "This connection has no valid Meta credential. Reconnect it."


class ConnectionBusyError(ConflictError):
    code = "WHATSAPP_CONNECTION_BUSY"
    default_message = "This connection is being set up. Wait for it to finish."


class SenderNotUsableError(ConflictError):
    """Raised by ``resolve_sender``; ``details["reason"]`` says why (spec section 8.5)."""

    code = "SENDER_NOT_USABLE"
    default_message = "This phone number cannot send messages right now."


class OnboardingProblem(Exception):  # noqa: N818  # a signal inside the pipeline, not an API error
    """A step found something a PERSON must fix (not a bug, not a Meta outage)."""

    def __init__(self, code: str, message: str, *, failed: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.failed = failed  # True = FAILED (start over); False = ACTION_REQUIRED
