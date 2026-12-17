"""Two-factor authentication with TOTP (the 6-digit codes of Google Authenticator, 1Password...).

How TOTP works: the phone and the server share a secret. Every 30 seconds both compute
HMAC(secret, current_time // 30) and turn it into 6 digits. A matching code proves the person
has the phone. We accept the previous/next 30-second step for clock drift, and remember the
last step used so the same code cannot be replayed within its lifetime.

Recovery codes: 10 single-use codes for when the phone is lost. Stored hashed, like passwords.
"""

from __future__ import annotations

import secrets
import time

import pyotp
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time import utcnow
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.crypto import SecretBox, constant_time_equals, hash_token
from app.modules.identity.exceptions import (
    InvalidMfaCodeError,
    MfaAlreadyEnabledError,
    MfaNotEnabledError,
    MfaSetupNotStartedError,
)
from app.modules.identity.models import User
from app.modules.identity.passwords import verify_password
from app.modules.identity.repository import AuthSessionRepository, RecoveryCodeRepository

_TOTP_STEP_SECONDS = 30
_ALLOWED_DRIFT_STEPS = 1
_RECOVERY_CODE_COUNT = 10
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i: easy to read aloud
_ISSUER = "CloudCode"


def _new_recovery_code() -> str:
    raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def _normalise_recovery_code(code: str) -> str:
    return code.replace("-", "").replace(" ", "").lower()


class MfaService:
    def __init__(self, session: Session, settings: Settings, secret_box: SecretBox) -> None:
        self.session = session
        self.settings = settings
        self.secret_box = secret_box
        self.recovery_codes = RecoveryCodeRepository(session)

    @property
    def _pepper(self) -> str:
        return self.settings.auth_refresh_token_pepper.get_secret_value()

    # --- enrollment ---------------------------------------------------------------------------

    def start_setup(self, user: User) -> tuple[str, str]:
        if user.mfa_enabled:
            raise MfaAlreadyEnabledError
        secret = pyotp.random_base32()
        user.mfa_pending_secret_encrypted = self.secret_box.encrypt(secret)
        self.session.commit()
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=_ISSUER)
        return secret, uri

    def confirm_setup(self, user: User, code: str, actor: AuditActor) -> list[str]:
        if user.mfa_enabled:
            raise MfaAlreadyEnabledError
        if user.mfa_pending_secret_encrypted is None:
            raise MfaSetupNotStartedError
        # Proves the authenticator app really has the secret before we start requiring it.
        if not self._check_totp(
            user, self.secret_box.decrypt(user.mfa_pending_secret_encrypted), code
        ):
            raise InvalidMfaCodeError
        user.mfa_secret_encrypted = user.mfa_pending_secret_encrypted
        user.mfa_pending_secret_encrypted = None
        user.mfa_enabled = True
        codes = [_new_recovery_code() for _ in range(_RECOVERY_CODE_COUNT)]
        self.recovery_codes.replace_all(
            user.id, [hash_token(_normalise_recovery_code(c), self._pepper) for c in codes]
        )
        record_audit(
            self.session,
            actor=actor,
            action="auth.mfa_enabled",
            organization_id=None,
            entity_type="user",
            entity_id=user.id,
        )
        self.session.commit()
        return codes

    def disable(self, user: User, *, password: str, code: str, actor: AuditActor) -> None:
        if not user.mfa_enabled or user.mfa_secret_encrypted is None:
            raise MfaNotEnabledError
        # Re-authenticate: a stolen, still-open session alone must not be able to remove MFA.
        if not verify_password(user.password_hash, password) or not self.verify_totp(user, code):
            raise InvalidMfaCodeError("The password or verification code is not valid.")
        user.mfa_enabled = False
        user.mfa_secret_encrypted = None
        user.mfa_last_used_step = None
        self.recovery_codes.delete_all(user.id)
        # Sign out other devices too: if MFA was removed by an attacker, they keep nothing.
        AuthSessionRepository(self.session).revoke_all_for_user(
            user.id, reason="mfa_disabled", now=utcnow()
        )
        record_audit(
            self.session,
            actor=actor,
            action="auth.mfa_disabled",
            organization_id=None,
            entity_type="user",
            entity_id=user.id,
        )
        self.session.commit()

    # --- verification -------------------------------------------------------------------------

    def verify_totp(self, user: User, code: str) -> bool:
        if user.mfa_secret_encrypted is None:
            return False
        return self._check_totp(user, self.secret_box.decrypt(user.mfa_secret_encrypted), code)

    def verify_recovery_code(self, user: User, code: str) -> bool:
        code_hash = hash_token(_normalise_recovery_code(code), self._pepper)
        return self.recovery_codes.consume(user.id, code_hash, utcnow())

    def _check_totp(self, user: User, secret: str, code: str) -> bool:
        totp = pyotp.TOTP(secret)
        current_step = int(time.time()) // _TOTP_STEP_SECONDS
        for step in range(
            current_step - _ALLOWED_DRIFT_STEPS, current_step + _ALLOWED_DRIFT_STEPS + 1
        ):
            if user.mfa_last_used_step is not None and step <= user.mfa_last_used_step:
                continue  # this code (or an older one) was already used: replay
            if constant_time_equals(totp.at(step * _TOTP_STEP_SECONDS), code):
                user.mfa_last_used_step = step
                return True
        return False
