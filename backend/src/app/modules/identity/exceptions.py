"""Identity errors. Messages are deliberately vague where precision would help an attacker."""

from __future__ import annotations

from app.core.errors import (
    AuthenticationRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationFailedError,
)


class InvalidCredentialsError(AuthenticationRequiredError):
    # Same answer for "no such email" and "wrong password": no account enumeration.
    code = "INVALID_CREDENTIALS"
    default_message = "Email or password is incorrect."


class AccountDisabledError(PermissionDeniedError):
    code = "ACCOUNT_DISABLED"
    default_message = "This account is disabled. Contact your administrator."


class InvalidMfaCodeError(AuthenticationRequiredError):
    code = "INVALID_MFA_CODE"
    default_message = "The verification code is not valid."


class SessionInvalidError(AuthenticationRequiredError):
    code = "SESSION_INVALID"
    default_message = "Your session has ended. Please sign in again."


class CsrfCheckFailedError(PermissionDeniedError):
    code = "CSRF_CHECK_FAILED"
    default_message = "The request could not be verified. Reload the page and try again."


class InvalidOrExpiredTokenError(ValidationFailedError):
    code = "TOKEN_INVALID_OR_EXPIRED"
    default_message = "This link is invalid or has expired. Request a new one."


class MfaAlreadyEnabledError(ConflictError):
    code = "MFA_ALREADY_ENABLED"
    default_message = "Two-factor authentication is already enabled."


class MfaNotEnabledError(ConflictError):
    code = "MFA_NOT_ENABLED"
    default_message = "Two-factor authentication is not enabled."


class MfaSetupNotStartedError(ConflictError):
    code = "MFA_SETUP_NOT_STARTED"
    default_message = "Start two-factor setup first."


class MemberAlreadyExistsError(ConflictError):
    code = "MEMBER_ALREADY_EXISTS"
    default_message = "This person is already a member of the organization."


class MemberNotFoundError(NotFoundError):
    code = "MEMBER_NOT_FOUND"
    default_message = "Member not found."


class LastAdminError(ConflictError):
    code = "LAST_ADMIN"
    default_message = "An organization must keep at least one active Client Admin."


class PasswordRequiredError(ValidationFailedError):
    code = "PASSWORD_REQUIRED"
    default_message = "Choose a password to finish creating your account."
