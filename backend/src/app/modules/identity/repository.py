"""Database access for identity tables. No business rules here, only queries."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import Row, delete, exists, func, select, update
from sqlalchemy.orm import Session

from app.db.tenancy import TenantScopedRepository, platform_scope
from app.modules.identity.models import (
    AuthSession,
    AuthToken,
    AuthTokenPurpose,
    MembershipStatus,
    MfaRecoveryCode,
    OrganizationMembership,
    OrganizationRole,
    PlatformRole,
    PlatformRoleAssignment,
    User,
)


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, user_id: UUID) -> User | None:
        return self.session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        return self.session.scalars(select(User).where(User.email == email.lower())).one_or_none()

    def add(self, user: User) -> User:
        self.session.add(user)
        self.session.flush()
        return user

    def platform_roles(self, user_id: UUID) -> frozenset[PlatformRole]:
        roles = self.session.scalars(
            select(PlatformRoleAssignment.role).where(PlatformRoleAssignment.user_id == user_id)
        )
        return frozenset(roles)

    def grant_platform_role(
        self, user_id: UUID, role: PlatformRole, granted_by: UUID | None
    ) -> None:
        if role not in self.platform_roles(user_id):
            self.session.add(
                PlatformRoleAssignment(user_id=user_id, role=role, granted_by_user_id=granted_by)
            )
            self.session.flush()


class AuthSessionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, auth_session: AuthSession) -> AuthSession:
        self.session.add(auth_session)
        self.session.flush()
        return auth_session

    def get_by_hash_for_update(self, token_hash: str) -> AuthSession | None:
        # FOR UPDATE: two simultaneous refreshes of one token are serialized, so only one
        # can rotate it; the other sees ``rotated_at`` set.
        return self.session.scalars(
            select(AuthSession).where(AuthSession.token_hash == token_hash).with_for_update()
        ).one_or_none()

    def family_is_active(self, family_id: UUID, now: datetime) -> bool:
        return bool(
            self.session.scalar(
                select(
                    exists().where(
                        AuthSession.family_id == family_id,
                        AuthSession.revoked_at.is_(None),
                        AuthSession.expires_at > now,
                    )
                )
            )
        )

    def revoke_family(self, family_id: UUID, *, reason: str, now: datetime) -> None:
        self.session.execute(
            update(AuthSession)
            .where(AuthSession.family_id == family_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )

    def revoke_all_for_user(self, user_id: UUID, *, reason: str, now: datetime) -> None:
        self.session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
        )

    def delete_expired(self, before: datetime) -> int:
        result = self.session.execute(delete(AuthSession).where(AuthSession.expires_at < before))
        return int(getattr(result, "rowcount", 0) or 0)


class AuthTokenRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, token: AuthToken) -> AuthToken:
        self.session.add(token)
        self.session.flush()
        return token

    def get_usable_for_update(
        self, token_hash: str, purpose: AuthTokenPurpose, now: datetime
    ) -> AuthToken | None:
        return self.session.scalars(
            select(AuthToken)
            .where(
                AuthToken.token_hash == token_hash,
                AuthToken.purpose == purpose,
                AuthToken.used_at.is_(None),
                AuthToken.expires_at > now,
            )
            .with_for_update()
        ).one_or_none()

    def invalidate_unused(
        self,
        user_id: UUID,
        purpose: AuthTokenPurpose,
        now: datetime,
        organization_id: UUID | None = None,
    ) -> None:
        """Only the newest link should work: older reset/invitation links stop working."""
        statement = (
            update(AuthToken)
            .where(
                AuthToken.user_id == user_id,
                AuthToken.purpose == purpose,
                AuthToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        if organization_id is not None:
            statement = statement.where(AuthToken.organization_id == organization_id)
        self.session.execute(statement)


class RecoveryCodeRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def replace_all(self, user_id: UUID, code_hashes: Sequence[str]) -> None:
        self.delete_all(user_id)
        self.session.add_all(MfaRecoveryCode(user_id=user_id, code_hash=h) for h in code_hashes)
        self.session.flush()

    def delete_all(self, user_id: UUID) -> None:
        self.session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))

    def consume(self, user_id: UUID, code_hash: str, now: datetime) -> bool:
        """Mark a recovery code used. Returns False if it does not exist or was used before."""
        result = self.session.execute(
            update(MfaRecoveryCode)
            .where(
                MfaRecoveryCode.user_id == user_id,
                MfaRecoveryCode.code_hash == code_hash,
                MfaRecoveryCode.used_at.is_(None),
            )
            .values(used_at=now)
        )
        return int(getattr(result, "rowcount", 0) or 0) == 1


class MembershipRepository(TenantScopedRepository[OrganizationMembership]):
    model = OrganizationMembership

    def get_for_user(self, user_id: UUID) -> OrganizationMembership | None:
        return self.session.scalars(
            self._select().where(OrganizationMembership.user_id == user_id)
        ).one_or_none()

    def list_with_users(
        self, *, limit: int, after: UUID | None = None
    ) -> Sequence[Row[OrganizationMembership, User]]:
        query = (
            select(OrganizationMembership, User)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.organization_id == self.organization_id)
            .order_by(OrganizationMembership.id)
            .limit(limit)
        )
        if after is not None:
            query = query.where(OrganizationMembership.id > after)
        return self.session.execute(query).all()

    def count_active_admins(self, *, excluding_user_id: UUID | None = None) -> int:
        query = (
            select(func.count())
            .select_from(OrganizationMembership)
            .where(
                OrganizationMembership.organization_id == self.organization_id,
                OrganizationMembership.role == OrganizationRole.ADMIN,
                OrganizationMembership.status == MembershipStatus.ACTIVE,
            )
        )
        if excluding_user_id is not None:
            query = query.where(OrganizationMembership.user_id != excluding_user_id)
        return int(self.session.scalar(query) or 0)


def active_memberships_for_user(
    session: Session, user_id: UUID
) -> Sequence[OrganizationMembership]:
    """All organizations this user belongs to. Crosses tenants, so it needs a platform scope,
    and it is filtered by ``user_id`` so it can only ever return the caller's own memberships."""
    with platform_scope(session):
        return session.scalars(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == MembershipStatus.ACTIVE,
            )
            .order_by(OrganizationMembership.created_at)
        ).all()
