"""Identity tables: users, platform roles, organization memberships, sessions, one-time tokens.

Why are users NOT tenant-scoped? One person (one email) can belong to several organizations,
e.g. an agency employee who helps three clients. The *membership* is tenant data (it lives in
one organization and is protected by RLS); the *user* is a global identity.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class UserStatus(StrEnum):
    PENDING = "pending"  # invited, has not set a password yet
    ACTIVE = "active"
    DISABLED = "disabled"  # blocked everywhere (platform action)


class PlatformRole(StrEnum):
    """CloudCode staff roles. Deliberately separate from client roles (spec section 19.2)."""

    SUPER_ADMIN = "platform_super_admin"
    ADMIN_SUPPORT = "platform_admin_support"


class OrganizationRole(StrEnum):
    ADMIN = "client_admin"
    MANAGER = "client_manager"
    AGENT = "agent"


class MembershipStatus(StrEnum):
    INVITED = "invited"
    ACTIVE = "active"
    DEACTIVATED = "deactivated"


class AuthTokenPurpose(StrEnum):
    PASSWORD_RESET = "password_reset"  # noqa: S105  # a purpose label, not a secret
    INVITATION = "invitation"


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    email: Mapped[str] = mapped_column(String(320), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    # Argon2id hash string (algorithm + parameters + salt + hash). NULL until a password is set.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[UserStatus] = mapped_column(
        str_enum_column_type(UserStatus, "user_status"), default=UserStatus.PENDING
    )
    password_changed_at: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]

    # MFA (TOTP). Secrets are ENCRYPTED (SecretBox): we must read them back to check codes.
    mfa_enabled: Mapped[bool] = mapped_column(default=False, server_default="false")
    mfa_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    mfa_pending_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    # Last accepted TOTP time step: the same 6-digit code cannot be replayed.
    mfa_last_used_step: Mapped[int | None] = mapped_column(BigInteger)


class PlatformRoleAssignment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "platform_role_assignments"
    __table_args__ = (UniqueConstraint("user_id", "role"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    role: Mapped[PlatformRole] = mapped_column(str_enum_column_type(PlatformRole, "platform_role"))
    granted_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    granted_by_user_id: Mapped[UUID | None]


class OrganizationMembership(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "organization_memberships"
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    role: Mapped[OrganizationRole] = mapped_column(
        str_enum_column_type(OrganizationRole, "organization_role")
    )
    status: Mapped[MembershipStatus] = mapped_column(
        str_enum_column_type(MembershipStatus, "membership_status"),
        default=MembershipStatus.INVITED,
    )
    invited_by_user_id: Mapped[UUID | None]
    invited_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    accepted_at: Mapped[datetime | None]
    deactivated_at: Mapped[datetime | None]


class AuthSession(UUIDPrimaryKeyMixin, Base):
    """One row per refresh token. Rotating a token adds a row to the same ``family_id``.

    family = one login on one device. Reuse of an already-rotated token means it was stolen,
    and the whole family is revoked (see ``auth_service.refresh``).
    """

    __tablename__ = "auth_sessions"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    family_id: Mapped[UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # never the token itself
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    expires_at: Mapped[datetime]  # absolute: rotation does not extend a session forever
    rotated_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    revoked_reason: Mapped[str | None] = mapped_column(String(50))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(300))


class AuthToken(UUIDPrimaryKeyMixin, Base):
    """Single-use, expiring tokens sent by email (password reset, invitation)."""

    __tablename__ = "auth_tokens"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    purpose: Mapped[AuthTokenPurpose] = mapped_column(
        str_enum_column_type(AuthTokenPurpose, "auth_token_purpose")
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class MfaRecoveryCode(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "mfa_recovery_codes"
    __table_args__ = (UniqueConstraint("user_id", "code_hash"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None]


class SupportAccessGrant(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """A time-bound, read-only window in which one platform staff member may look at one
    organization's data (spec section 24: support access to customer content).

    Opening and ending a grant are audited, and the organization can see and end its grants.
    While a grant is open, the access check gives that person a fixed read-only permission set,
    on safe HTTP methods only (see ``SUPPORT_READ_PERMISSIONS``).
    """

    __tablename__ = "support_access_grants"
    __table_args__ = (CheckConstraint("expires_at > created_at", name="expires_after_created"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    expires_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    ended_by_user_id: Mapped[UUID | None]
