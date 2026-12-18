"""Time-bound support access: platform staff reading one customer's data for a stated reason.

A grant is opened by the staff member (``platform.support_access``), lasts a few minutes to a few
hours and can be ended early by them or by the organization's admins. Opening and ending are
audited in the organization's own audit log, so the customer sees who looked and why.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.identity.models import SupportAccessGrant


class SupportGrantNotFoundError(NotFoundError):
    code = "SUPPORT_GRANT_NOT_FOUND"
    default_message = "No such support access grant."


class SupportGrantAlreadyOpenError(ConflictError):
    code = "SUPPORT_GRANT_ALREADY_OPEN"
    default_message = "You already have open support access to this organization."


def active_grant(
    session: Session, organization_id: UUID, user_id: UUID, now: datetime | None = None
) -> SupportAccessGrant | None:
    """The person's open grant for this organization, if any. Needs the tenant bound (RLS)."""
    moment = now or utcnow()
    return session.scalar(
        select(SupportAccessGrant)
        .where(
            SupportAccessGrant.organization_id == organization_id,
            SupportAccessGrant.user_id == user_id,
            SupportAccessGrant.ended_at.is_(None),
            SupportAccessGrant.expires_at > moment,
        )
        .order_by(SupportAccessGrant.id.desc())
        .limit(1)
    )


def open_grant(
    session: Session,
    *,
    organization_id: UUID,
    user_id: UUID,
    actor: AuditActor,
    reason: str,
    minutes: int,
) -> SupportAccessGrant:
    bind_tenant(session, organization_id)
    now = utcnow()
    if active_grant(session, organization_id, user_id, now) is not None:
        raise SupportGrantAlreadyOpenError
    grant = SupportAccessGrant(
        organization_id=organization_id,
        user_id=user_id,
        reason=reason,
        created_at=now,
        expires_at=now + timedelta(minutes=minutes),
    )
    session.add(grant)
    session.flush()
    record_audit(
        session,
        actor=actor,
        action="support_access.opened",
        organization_id=organization_id,
        entity_type="support_access_grant",
        entity_id=grant.id,
        summary={"reason": reason, "minutes": minutes, "user_id": str(user_id)},
    )
    return grant


def end_grant(
    session: Session,
    *,
    organization_id: UUID,
    grant_id: UUID,
    actor: AuditActor,
    only_user_id: UUID | None = None,
) -> SupportAccessGrant:
    """End a grant now. ``only_user_id`` limits it to that person's own grants (staff side)."""
    bind_tenant(session, organization_id)
    grant = session.scalar(
        select(SupportAccessGrant)
        .where(
            SupportAccessGrant.organization_id == organization_id,
            SupportAccessGrant.id == grant_id,
        )
        .with_for_update()
    )
    if grant is None or (only_user_id is not None and grant.user_id != only_user_id):
        raise SupportGrantNotFoundError
    now = utcnow()
    if grant.ended_at is None and grant.expires_at > now:
        grant.ended_at = now
        grant.ended_by_user_id = actor.user_id
        record_audit(
            session,
            actor=actor,
            action="support_access.ended",
            organization_id=organization_id,
            entity_type="support_access_grant",
            entity_id=grant.id,
            summary={"user_id": str(grant.user_id)},
        )
    return grant


def list_organization_grants(
    session: Session, organization_id: UUID, *, limit: int = 50
) -> Sequence[SupportAccessGrant]:
    """Newest first, open and past. Needs the tenant bound (RLS)."""
    return session.scalars(
        select(SupportAccessGrant)
        .where(SupportAccessGrant.organization_id == organization_id)
        .order_by(SupportAccessGrant.id.desc())
        .limit(limit)
    ).all()


def list_user_grants(
    session: Session, user_id: UUID, *, limit: int = 50
) -> Sequence[SupportAccessGrant]:
    """One staff member's grants across organizations, newest first (platform read)."""
    with platform_scope(session):
        return session.scalars(
            select(SupportAccessGrant)
            .where(SupportAccessGrant.user_id == user_id)
            .order_by(SupportAccessGrant.id.desc())
            .limit(limit)
        ).all()
