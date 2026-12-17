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

from app.modules.identity.models import MembershipStatus, OrganizationMembership, User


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
