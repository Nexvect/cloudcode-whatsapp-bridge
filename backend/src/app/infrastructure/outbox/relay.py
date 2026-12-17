"""The outbox relay: moves committed events from Postgres to the message broker.

Runs periodically (Celery beat). Several relays may run at once: ``FOR UPDATE SKIP LOCKED``
makes each one claim different rows, so no event is handed out twice *by the relay*. Duplicates
can still happen (e.g. the broker accepted the message but our commit then failed), which is
why every consumer must be idempotent (see ``mark_event_processed``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.time import utcnow
from app.infrastructure.outbox.models import OutboxEvent, OutboxStatus
from app.infrastructure.outbox.service import EventEnvelope

logger = get_logger(__name__)

MAX_BACKOFF_SECONDS = 300


class EventPublisher(Protocol):
    """Anything that can hand an event to the workers (Celery in production, a fake in tests)."""

    def publish(self, envelope: EventEnvelope) -> None: ...


@dataclass(frozen=True, slots=True)
class RelayResult:
    published: int = 0
    retry_scheduled: int = 0
    dead: int = 0


def retry_delay(attempts: int) -> timedelta:
    """Exponential backoff: 2s, 4s, 8s, ... capped at 5 minutes."""
    return timedelta(seconds=min(2**attempts, MAX_BACKOFF_SECONDS))


def relay_pending_events(
    session: Session,
    publisher: EventPublisher,
    *,
    batch_size: int,
    max_attempts: int,
    now: datetime | None = None,
) -> RelayResult:
    """Publish up to ``batch_size`` due events. The caller commits the transaction."""
    now = now or utcnow()
    events = session.scalars(
        select(OutboxEvent)
        .where(OutboxEvent.status == OutboxStatus.PENDING, OutboxEvent.next_attempt_at <= now)
        .order_by(OutboxEvent.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()

    published = retry_scheduled = dead = 0
    for event in events:
        try:
            publisher.publish(EventEnvelope.from_event(event))
        except Exception as exc:  # any broker failure → retry later, never crash the batch
            event.attempts += 1
            # Store only the exception type: messages can contain connection strings.
            event.last_error = type(exc).__name__
            if event.attempts >= max_attempts:
                event.status = OutboxStatus.DEAD
                dead += 1
                logger.error(
                    "outbox.event_dead",
                    event_id=str(event.id),
                    event_type=event.event_type,
                    attempts=event.attempts,
                    exc_info=exc,
                )
            else:
                event.next_attempt_at = now + retry_delay(event.attempts)
                retry_scheduled += 1
                logger.warning(
                    "outbox.publish_failed",
                    event_id=str(event.id),
                    event_type=event.event_type,
                    attempts=event.attempts,
                    error_type=type(exc).__name__,
                )
        else:
            event.status = OutboxStatus.PUBLISHED
            event.published_at = now
            published += 1

    session.flush()
    return RelayResult(published=published, retry_scheduled=retry_scheduled, dead=dead)
