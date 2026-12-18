"""Writing and reading audit events.

``record_audit`` adds the event to the CURRENT transaction. If the business change rolls back,
its audit event rolls back too: we never record something that did not happen, and never do
something without recording it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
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


def list_audit_events(  # one parameter per filter
    session: Session,
    *,
    organization_id: UUID | None,
    limit: int,
    before: UUID | None = None,
    action: str | None = None,
    actor_user_id: UUID | None = None,
    entity_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    all_organizations: bool = False,
) -> Sequence[AuditEvent]:
    """Newest first. ``before`` is a keyset cursor (UUIDv7 ids sort by time).

    ``all_organizations=True`` (platform audit search) ignores ``organization_id`` unless it is
    given, and must run inside ``platform_scope``: RLS hides other tenants' rows otherwise.
    """
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
    if not all_organizations or organization_id is not None:
        query = query.where(AuditEvent.organization_id == organization_id)
    if before is not None:
        query = query.where(AuditEvent.id < before)
    if action is not None:
        if action.endswith("*"):
            query = query.where(AuditEvent.action.startswith(action[:-1], autoescape=True))
        else:
            query = query.where(AuditEvent.action == action)
    if actor_user_id is not None:
        query = query.where(AuditEvent.actor_user_id == actor_user_id)
    if entity_type is not None:
        query = query.where(AuditEvent.entity_type == entity_type)
    if since is not None:
        query = query.where(AuditEvent.occurred_at >= since)
    if until is not None:
        query = query.where(AuditEvent.occurred_at < until)
    return session.scalars(query).all()
