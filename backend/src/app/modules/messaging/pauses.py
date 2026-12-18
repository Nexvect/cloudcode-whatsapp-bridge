"""Kill switches (spec section 24.4): platform-wide, per organization, and per number.

Number pauses live on ``meta_phone_numbers.sending_paused`` (managed by admins of the tenant).
Platform and organization pauses are rows in ``outbound_pauses``, managed by platform staff.
A pause HOLDS queued messages; it never rejects them. Inbound messages are always stored.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.db.tenancy import platform_scope
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.messaging.models import OutboundPause, PauseScope

PAUSED_PLATFORM = "paused_platform"
PAUSED_ORGANIZATION = "paused_organization"
PAUSED_NUMBER = "paused_number"


def active_pause_reason(
    session: Session, organization_id: UUID, *, number_paused: bool = False
) -> str | None:
    """Return why sending is held right now, or None if it may go ahead."""
    rows = session.scalars(
        select(OutboundPause.scope).where(
            or_(
                OutboundPause.scope == PauseScope.PLATFORM,
                OutboundPause.organization_id == organization_id,
            )
        )
    ).all()
    if PauseScope.PLATFORM in rows:
        return PAUSED_PLATFORM
    if rows:
        return PAUSED_ORGANIZATION
    if number_paused:
        return PAUSED_NUMBER
    return None


def list_pauses(session: Session) -> list[OutboundPause]:
    with platform_scope(session):
        return list(session.scalars(select(OutboundPause).order_by(OutboundPause.created_at)))


def set_pause(
    session: Session,
    *,
    actor: AuditActor,
    organization_id: UUID | None,
    reason: str,
) -> OutboundPause:
    """Create the pause, or update its reason if it already exists. Audited."""
    scope = PauseScope.PLATFORM if organization_id is None else PauseScope.ORGANIZATION
    query = select(OutboundPause).where(OutboundPause.scope == scope)
    if organization_id is not None:
        query = query.where(OutboundPause.organization_id == organization_id)
    pause = session.scalars(query.with_for_update()).one_or_none()
    if pause is None:
        pause = OutboundPause(
            scope=scope,
            organization_id=organization_id,
            reason=reason,
            created_by_user_id=actor.user_id,
        )
        session.add(pause)
    else:
        pause.reason = reason
    session.flush()
    record_audit(
        session,
        actor=actor,
        action="messaging.outbound_paused",
        organization_id=organization_id,
        entity_type="outbound_pause",
        entity_id=pause.id,
        summary={"scope": scope.value, "reason": reason},
    )
    session.commit()
    return pause


def clear_pause(session: Session, *, actor: AuditActor, organization_id: UUID | None) -> bool:
    scope = PauseScope.PLATFORM if organization_id is None else PauseScope.ORGANIZATION
    statement = delete(OutboundPause).where(OutboundPause.scope == scope)
    if organization_id is not None:
        statement = statement.where(OutboundPause.organization_id == organization_id)
    removed = int(getattr(session.execute(statement), "rowcount", 0) or 0)
    if removed:
        record_audit(
            session,
            actor=actor,
            action="messaging.outbound_resumed",
            organization_id=organization_id,
            entity_type="outbound_pause",
            summary={"scope": scope.value},
        )
    session.commit()
    return removed > 0


def pause_overview(session: Session) -> tuple[bool, set[UUID]]:
    """(is all platform sending paused?, organizations whose sending is paused)."""
    rows = list_pauses(session)
    platform = any(row.scope is PauseScope.PLATFORM for row in rows)
    organizations = {
        row.organization_id
        for row in rows
        if row.scope is PauseScope.ORGANIZATION and row.organization_id is not None
    }
    return platform, organizations
