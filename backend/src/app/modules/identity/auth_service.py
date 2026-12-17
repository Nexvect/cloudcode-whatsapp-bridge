"""Authentication: login, MFA step, session refresh/rotation, logout, password reset,
invitation acceptance, and turning an access token back into a ``Principal``.

Session design (ADR 0008), from the browser's point of view:

    access token   JWT, 15 min, kept in JavaScript MEMORY only (never localStorage, which any
                   injected script could read and send away).
    refresh token  random, 30 days, HttpOnly cookie (JavaScript cannot read it), only sent to
                   /api/v1/auth. Stored server-side as a hash, so it can be revoked.

Every refresh ROTATES the refresh token: the old one stops working. If an old one is ever
presented again, two parties hold the same token. One of them is a thief, so we revoke the
whole session family and both must log in again.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.ids import new_id
from app.core.time import utcnow
from app.db.tenancy import bind_tenant
from app.infrastructure import outbox
from app.infrastructure.audit import AuditActor, AuditActorType, record_audit
from app.infrastructure.crypto import SecretBox, hash_token, new_token
from app.infrastructure.rate_limit import RateLimiter
from app.infrastructure.web.request_meta import RequestMeta
from app.modules.identity.access import Principal
from app.modules.identity.events import PASSWORD_RESET_REQUESTED
from app.modules.identity.exceptions import (
    AccountDisabledError,
    InvalidCredentialsError,
    InvalidMfaCodeError,
    InvalidOrExpiredTokenError,
    PasswordRequiredError,
    SessionInvalidError,
)
from app.modules.identity.mfa import MfaService
from app.modules.identity.models import (
    AuthSession,
    AuthToken,
    AuthTokenPurpose,
    MembershipStatus,
    User,
    UserStatus,
)
from app.modules.identity.passwords import (
    hash_password,
    needs_rehash,
    validate_new_password,
    verify_password,
)
from app.modules.identity.repository import (
    AuthSessionRepository,
    AuthTokenRepository,
    MembershipRepository,
    UserRepository,
)
from app.modules.identity.tokens import (
    decode_access_token,
    decode_mfa_challenge,
    issue_access_token,
    issue_mfa_challenge,
)

# Two browser tabs may refresh at the same moment. The loser presents a token that was rotated
# a few seconds ago: that is a race, not theft, so we reject it without revoking the family.
_ROTATION_GRACE = timedelta(seconds=10)
_MFA_ATTEMPTS = 10
_RESET_REQUESTS_PER_EMAIL = 5
_RESET_REQUESTS_PER_IP = 20


@dataclass(frozen=True, slots=True)
class IssuedSession:
    access_token: str
    expires_in: int
    refresh_token: str
    refresh_expires_at: datetime


@dataclass(frozen=True, slots=True)
class LoginOutcome:
    session: IssuedSession | None = None
    mfa_token: str | None = None


def _actor(meta: RequestMeta, user_id: UUID | None = None) -> AuditActor:
    return AuditActor(
        type=AuditActorType.USER if user_id else AuditActorType.ANONYMOUS,
        user_id=user_id,
        ip_address=meta.ip_address,
        user_agent=meta.user_agent,
    )


class AuthService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        rate_limiter: RateLimiter,
        secret_box: SecretBox,
    ) -> None:
        self.session = session
        self.settings = settings
        self.rate_limiter = rate_limiter
        self.secret_box = secret_box
        self.users = UserRepository(session)
        self.sessions = AuthSessionRepository(session)
        self.tokens = AuthTokenRepository(session)
        self.mfa = MfaService(session, settings, secret_box)

    @property
    def _pepper(self) -> str:
        return self.settings.auth_refresh_token_pepper.get_secret_value()

    def _limit(self, key: str, limit: int) -> None:
        self.rate_limiter.hit(
            key, limit=limit, window_seconds=self.settings.auth_rate_limit_window_seconds
        )

    def _email_key(self, email: str) -> str:
        # Rate-limit keys live in Redis: use a hash, not the email address itself.
        return hash_token(email, self._pepper)[:32]

    # --- login --------------------------------------------------------------------------------

    def login(self, email: str, password: str, meta: RequestMeta) -> LoginOutcome:
        self._limit(f"login:ip:{meta.ip_address}", self.settings.auth_login_attempts_per_ip)
        self._limit(
            f"login:email:{self._email_key(email)}", self.settings.auth_login_attempts_per_email
        )

        user = self.users.get_by_email(email)
        # Always run the (slow) hash check, even for unknown emails: equal timing.
        password_ok = verify_password(user.password_hash if user else None, password)
        if user is None or not password_ok:
            record_audit(
                self.session,
                actor=_actor(meta, user.id if user else None),
                action="auth.login_failed",
                organization_id=None,
                entity_type="user" if user else None,
                entity_id=user.id if user else None,
                summary={"reason": "invalid_credentials"},
            )
            self.session.commit()
            raise InvalidCredentialsError
        if user.status is not UserStatus.ACTIVE:
            record_audit(
                self.session,
                actor=_actor(meta, user.id),
                action="auth.login_failed",
                organization_id=None,
                entity_type="user",
                entity_id=user.id,
                summary={"reason": f"user_{user.status.value}"},
            )
            self.session.commit()
            raise AccountDisabledError

        if user.password_hash and needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
        self.rate_limiter.reset(
            f"login:email:{self._email_key(email)}",
            window_seconds=self.settings.auth_rate_limit_window_seconds,
        )

        if user.mfa_enabled:
            self.session.commit()
            return LoginOutcome(mfa_token=issue_mfa_challenge(self.settings, user_id=user.id))

        issued = self._start_session(user, meta)
        record_audit(
            self.session,
            actor=_actor(meta, user.id),
            action="auth.login_succeeded",
            organization_id=None,
            entity_type="user",
            entity_id=user.id,
        )
        self.session.commit()
        return LoginOutcome(session=issued)

    def complete_mfa(
        self, mfa_token: str, *, code: str | None, recovery_code: str | None, meta: RequestMeta
    ) -> IssuedSession:
        user_id = decode_mfa_challenge(self.settings, mfa_token)
        self._limit(f"mfa:user:{user_id}", _MFA_ATTEMPTS)
        user = self.users.get(user_id)
        if user is None or user.status is not UserStatus.ACTIVE or not user.mfa_enabled:
            raise SessionInvalidError

        verified = (
            self.mfa.verify_totp(user, code)
            if code is not None
            else recovery_code is not None and self.mfa.verify_recovery_code(user, recovery_code)
        )
        if not verified:
            record_audit(
                self.session,
                actor=_actor(meta, user.id),
                action="auth.mfa_failed",
                organization_id=None,
                entity_type="user",
                entity_id=user.id,
            )
            self.session.commit()
            raise InvalidMfaCodeError

        issued = self._start_session(user, meta)
        record_audit(
            self.session,
            actor=_actor(meta, user.id),
            action="auth.login_succeeded",
            organization_id=None,
            entity_type="user",
            entity_id=user.id,
            summary={"mfa": "recovery_code" if recovery_code else "totp"},
        )
        self.session.commit()
        return issued

    def _start_session(
        self,
        user: User,
        meta: RequestMeta,
        *,
        family_id: UUID | None = None,
        expires_at: datetime | None = None,
    ) -> IssuedSession:
        now = utcnow()
        refresh_token = new_token()
        family = family_id or new_id()
        expiry = expires_at or now + timedelta(seconds=self.settings.auth_refresh_token_ttl_seconds)
        self.sessions.add(
            AuthSession(
                user_id=user.id,
                family_id=family,
                token_hash=hash_token(refresh_token, self._pepper),
                expires_at=expiry,
                ip_address=meta.ip_address,
                user_agent=(meta.user_agent or "")[:300] or None,
            )
        )
        if family_id is None:
            user.last_login_at = now
        return IssuedSession(
            access_token=issue_access_token(
                self.settings, user_id=user.id, session_family_id=family
            ),
            expires_in=self.settings.auth_access_token_ttl_seconds,
            refresh_token=refresh_token,
            refresh_expires_at=expiry,
        )

    # --- refresh / logout ---------------------------------------------------------------------

    def refresh(self, refresh_token: str | None, meta: RequestMeta) -> IssuedSession:
        if not refresh_token:
            raise SessionInvalidError
        now = utcnow()
        current = self.sessions.get_by_hash_for_update(hash_token(refresh_token, self._pepper))
        if current is None or current.revoked_at is not None or current.expires_at <= now:
            raise SessionInvalidError

        if current.rotated_at is not None:
            if now - current.rotated_at <= _ROTATION_GRACE:
                raise SessionInvalidError  # concurrent refresh race: the client retries
            # Reuse of an old token: assume theft and end the session everywhere.
            self.sessions.revoke_family(current.family_id, reason="refresh_reuse", now=now)
            record_audit(
                self.session,
                actor=_actor(meta, current.user_id),
                action="auth.refresh_token_reuse_detected",
                organization_id=None,
                entity_type="user",
                entity_id=current.user_id,
                summary={"session_family_id": str(current.family_id)},
            )
            self.session.commit()
            raise SessionInvalidError

        user = self.users.get(current.user_id)
        if user is None or user.status is not UserStatus.ACTIVE:
            self.sessions.revoke_family(current.family_id, reason="user_inactive", now=now)
            self.session.commit()
            raise SessionInvalidError

        current.rotated_at = now
        issued = self._start_session(
            user, meta, family_id=current.family_id, expires_at=current.expires_at
        )
        self.session.commit()
        return issued

    def logout(self, refresh_token: str | None, meta: RequestMeta) -> None:
        if not refresh_token:
            return
        current = self.sessions.get_by_hash_for_update(hash_token(refresh_token, self._pepper))
        if current is None:
            return
        self.sessions.revoke_family(current.family_id, reason="logout", now=utcnow())
        record_audit(
            self.session,
            actor=_actor(meta, current.user_id),
            action="auth.logout",
            organization_id=None,
            entity_type="user",
            entity_id=current.user_id,
        )
        self.session.commit()

    def authenticate(self, access_token: str, meta: RequestMeta) -> Principal:
        """Access token → Principal. Also checks the session was not revoked (logout works
        immediately) and the user is still active (disabling works immediately)."""
        claims = decode_access_token(self.settings, access_token)
        user = self.users.get(claims.user_id)
        if (
            user is None
            or user.status is not UserStatus.ACTIVE
            or not self.sessions.family_is_active(claims.session_family_id, utcnow())
        ):
            raise SessionInvalidError
        return Principal(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            session_family_id=claims.session_family_id,
            platform_roles=self.users.platform_roles(user.id),
            ip_address=meta.ip_address,
            user_agent=meta.user_agent,
        )

    # --- password reset -----------------------------------------------------------------------

    def request_password_reset(self, email: str, meta: RequestMeta) -> None:
        """Always "succeeds" from the caller's view: the response must not reveal whether the
        email has an account (otherwise this endpoint becomes an account-finder)."""
        self._limit(f"reset:ip:{meta.ip_address}", _RESET_REQUESTS_PER_IP)
        self._limit(f"reset:email:{self._email_key(email)}", _RESET_REQUESTS_PER_EMAIL)
        user = self.users.get_by_email(email)
        if user is None or user.status is not UserStatus.ACTIVE:
            return
        now = utcnow()
        self.tokens.invalidate_unused(user.id, AuthTokenPurpose.PASSWORD_RESET, now)
        token = new_token()
        self.tokens.add(
            AuthToken(
                user_id=user.id,
                purpose=AuthTokenPurpose.PASSWORD_RESET,
                token_hash=hash_token(token, self._pepper),
                expires_at=now + timedelta(seconds=self.settings.auth_password_reset_ttl_seconds),
            )
        )
        outbox.add_event(
            self.session,
            event_type=PASSWORD_RESET_REQUESTED,
            aggregate_type="user",
            aggregate_id=user.id,
            # The email task needs the raw token to build the link. It travels ENCRYPTED, so
            # the outbox table never holds a usable reset token.
            payload={"user_id": str(user.id), "token_ciphertext": self.secret_box.encrypt(token)},
        )
        record_audit(
            self.session,
            actor=_actor(meta, None),
            action="auth.password_reset_requested",
            organization_id=None,
            entity_type="user",
            entity_id=user.id,
        )
        self.session.commit()

    def reset_password(self, token: str, new_password: str, meta: RequestMeta) -> None:
        self._limit(f"reset:ip:{meta.ip_address}", _RESET_REQUESTS_PER_IP)
        now = utcnow()
        stored = self.tokens.get_usable_for_update(
            hash_token(token, self._pepper), AuthTokenPurpose.PASSWORD_RESET, now
        )
        user = self.users.get(stored.user_id) if stored else None
        if stored is None or user is None or user.status is not UserStatus.ACTIVE:
            raise InvalidOrExpiredTokenError
        validate_new_password(new_password, email=user.email)
        user.password_hash = hash_password(new_password)
        user.password_changed_at = now
        stored.used_at = now
        # Whoever had the old password may still have sessions: end all of them.
        self.sessions.revoke_all_for_user(user.id, reason="password_reset", now=now)
        record_audit(
            self.session,
            actor=_actor(meta, user.id),
            action="auth.password_reset_completed",
            organization_id=None,
            entity_type="user",
            entity_id=user.id,
        )
        self.session.commit()

    # --- invitations --------------------------------------------------------------------------

    def accept_invitation(
        self, token: str, *, full_name: str | None, password: str | None, meta: RequestMeta
    ) -> tuple[UUID, str]:
        self._limit(f"invite:ip:{meta.ip_address}", _RESET_REQUESTS_PER_IP)
        now = utcnow()
        stored = self.tokens.get_usable_for_update(
            hash_token(token, self._pepper), AuthTokenPurpose.INVITATION, now
        )
        if stored is None or stored.organization_id is None:
            raise InvalidOrExpiredTokenError
        user = self.users.get(stored.user_id)
        if user is None or user.status is UserStatus.DISABLED:
            raise InvalidOrExpiredTokenError

        bind_tenant(self.session, stored.organization_id)
        membership = MembershipRepository(self.session, stored.organization_id).get_for_user(
            user.id
        )
        if membership is None or membership.status is not MembershipStatus.INVITED:
            raise InvalidOrExpiredTokenError

        if user.password_hash is None:
            # New person: the invitation link (sent to their inbox) proves they own the email.
            if password is None:
                raise PasswordRequiredError
            validate_new_password(password, email=user.email)
            user.password_hash = hash_password(password)
            user.password_changed_at = now
            if full_name:
                user.full_name = full_name
            user.status = UserStatus.ACTIVE
        # An existing account keeps its password: an invitation can never change it.

        membership.status = MembershipStatus.ACTIVE
        membership.accepted_at = now
        stored.used_at = now
        record_audit(
            self.session,
            actor=_actor(meta, user.id),
            action="membership.invitation_accepted",
            organization_id=stored.organization_id,
            entity_type="membership",
            entity_id=membership.id,
        )
        self.session.commit()
        return stored.organization_id, user.email
