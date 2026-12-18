"""Operator views of the outbox: what is waiting, what died, and putting a dead event back."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.infrastructure.outbox.models import OutboxEvent, OutboxStatus


@dataclass(frozen=True, slots=True)
class OutboxStats:
    pending: int
    dead: int
    oldest_pending_seconds: float | None


def outbox_stats(session: Session) -> OutboxStats:
    pending, oldest = session.execute(
        select(func.count(), func.min(OutboxEvent.created_at)).where(
            OutboxEvent.status == OutboxStatus.PENDING
        )
    ).one()
    dead = session.scalar(
        select(func.count()).select_from(OutboxEvent).where(OutboxEvent.status == OutboxStatus.DEAD)
    )
    return OutboxStats(
        pending=int(pending or 0),
        dead=int(dead or 0),
        oldest_pending_seconds=(utcnow() - oldest).total_seconds() if oldest else None,
    )


def list_outbox_events(
    session: Session,
    *,
    status: OutboxStatus,
    limit: int,
    before: UUID | None = None,
    organization_id: UUID | None = None,
) -> Sequence[OutboxEvent]:
    query = (
        select(OutboxEvent)
        .where(OutboxEvent.status == status)
        .order_by(OutboxEvent.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(OutboxEvent.id < before)
    if organization_id is not None:
        query = query.where(OutboxEvent.organization_id == organization_id)
    return session.scalars(query).all()


def requeue_dead_event(session: Session, event_id: UUID) -> OutboxEvent | None:
    """Give a dead event a fresh set of attempts. None if there is no such dead event.

    Safe to repeat: handlers are idempotent (``mark_event_processed``), so an event that did
    reach its handler before dying is not handled twice.
    """
    event = session.scalar(
        select(OutboxEvent)
        .where(OutboxEvent.id == event_id, OutboxEvent.status == OutboxStatus.DEAD)
        .with_for_update()
    )
    if event is None:
        return None
    event.status = OutboxStatus.PENDING
    event.attempts = 0
    event.next_attempt_at = utcnow()
    return event
