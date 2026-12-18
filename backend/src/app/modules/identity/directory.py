"""Read-only lookups other modules may use (teams, inbox, ...) without touching identity tables.

Modules must not query another module's tables directly. They ask through this small API,
so identity can change its storage without breaking them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.modules.identity.models import (
    MembershipStatus,
    OrganizationMembership,
    OrganizationRole,
    User,
    UserStatus,
)
from app.modules.identity.permissions import Permission, permissions_for
from app.modules.identity.repository import AuthSessionRepository


@dataclass(frozen=True, slots=True)
class UserSummary:
    id: UUID
    email: str
    full_name: str


def user_summaries(session: Session, user_ids: Iterable[UUID]) -> dict[UUID, UserSummary]:
    ids = list(set(user_ids))
    if not ids:
        return {}
    users = session.scalars(select(User).where(User.id.in_(ids)))
    return {u.id: UserSummary(id=u.id, email=u.email, full_name=u.full_name) for u in users}


def is_organization_member(session: Session, organization_id: UUID, user_id: UUID) -> bool:
    """True for invited or active members (not deactivated). Needs the tenant bound (RLS)."""
    status = session.scalar(
        select(OrganizationMembership.status).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
        )
    )
    return status is not None and status is not MembershipStatus.DEACTIVATED


def active_member_role(
    session: Session, organization_id: UUID, user_id: UUID
) -> OrganizationRole | None:
    """The person's role if they are an ACTIVE member with an active account, else None.

    Needs the tenant bound (RLS). Used where a decision must follow membership changes at
    once, such as who may still see the inbox.
    """
    row = session.execute(
        select(OrganizationMembership.role, User.status)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
        )
    ).one_or_none()
    if row is None or row[1] is not UserStatus.ACTIVE:
        return None
    return row[0]


def active_members(
    session: Session, organization_id: UUID, *, user_ids: Iterable[UUID] | None = None
) -> dict[UUID, OrganizationRole]:
    """Active members with active accounts, and their roles. Needs the tenant bound (RLS).

    ``user_ids`` narrows the answer to those people (the rest are not members, or inactive).
    """
    query = (
        select(OrganizationMembership.user_id, OrganizationMembership.role)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.status == MembershipStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
    )
    if user_ids is not None:
        wanted = list(set(user_ids))
        if not wanted:
            return {}
        query = query.where(OrganizationMembership.user_id.in_(wanted))
    return {row[0]: row[1] for row in session.execute(query)}


def members_with_permission(
    session: Session, organization_id: UUID, permission: Permission
) -> set[UUID]:
    """Active members whose role grants ``permission``. Needs the tenant bound (RLS)."""
    return {
        user_id
        for user_id, role in active_members(session, organization_id).items()
        if permission in permissions_for(role)
    }


def session_family_active(session: Session, family_id: UUID) -> bool:
    """False once the sign-in session was logged out, revoked or expired."""
    return AuthSessionRepository(session).family_is_active(family_id, utcnow())
