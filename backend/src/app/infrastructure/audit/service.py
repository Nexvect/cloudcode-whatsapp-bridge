"""Writing and reading audit events.

``record_audit`` adds the event to the CURRENT transaction. If the business change rolls back,
its audit event rolls back too: we never record something that did not happen, and never do
something without recording it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import get_request_id
from app.db.tenancy import platform_scope
from app.infrastructure.audit.models import AuditActorType, AuditEvent

_MAX_USER_AGENT = 300


@dataclass(frozen=True, slots=True)
class AuditActor:
    type: AuditActorType
    user_id: UUID | None = None
    ip_address: str | None = None
    user_agent: str | None = None

    @classmethod
    def system(cls) -> AuditActor:
        return cls(type=AuditActorType.SYSTEM)


def record_audit(
    session: Session,
    *,
    actor: AuditActor,
    action: str,
    organization_id: UUID | None,
    entity_type: str | None = None,
    entity_id: UUID | str | None = None,
    summary: Mapping[str, object] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        organization_id=organization_id,
        actor_type=actor.type,
        actor_user_id=actor.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        summary=dict(summary or {}),
        ip_address=actor.ip_address,
        user_agent=(actor.user_agent or "")[:_MAX_USER_AGENT] or None,
        request_id=get_request_id(),
    )
    # Trusted infrastructure write: it may record platform events (no organization) or events
    # during requests that have no tenant bound yet (login). The organization is set explicitly.
    with platform_scope(session):
        session.add(event)
        session.flush()
    return event


def list_audit_events(
    session: Session,
    *,
    organization_id: UUID,
    limit: int,
    before: UUID | None = None,
    action: str | None = None,
    actor_user_id: UUID | None = None,
) -> Sequence[AuditEvent]:
    """Newest first. ``before`` is a keyset cursor (UUIDv7 ids sort by time)."""
    query = (
        select(AuditEvent)
        .where(AuditEvent.organization_id == organization_id)
        .order_by(AuditEvent.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(AuditEvent.id < before)
    if action is not None:
        query = query.where(AuditEvent.action == action)
    if actor_user_id is not None:
        query = query.where(AuditEvent.actor_user_id == actor_user_id)
    return session.scalars(query).all()
