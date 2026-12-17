"""Writing outbox events and recording processed events."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.context import get_request_id
from app.infrastructure.outbox.models import OutboxEvent, ProcessedEvent


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    """What a worker receives: the event plus the metadata needed for tracing and idempotency.

    Only JSON-friendly values cross the broker (Celery is configured to accept JSON only).
    """

    event_id: UUID
    event_type: str
    aggregate_type: str
    aggregate_id: UUID
    organization_id: UUID | None
    request_id: str | None
    occurred_at: datetime
    payload: dict[str, Any]

    @classmethod
    def from_event(cls, event: OutboxEvent) -> EventEnvelope:
        return cls(
            event_id=event.id,
            event_type=event.event_type,
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            organization_id=event.organization_id,
            request_id=event.request_id,
            occurred_at=event.created_at,
            payload=dict(event.payload),
        )

    def to_message(self) -> dict[str, Any]:
        return {
            "event_id": str(self.event_id),
            "event_type": self.event_type,
            "aggregate_type": self.aggregate_type,
            "aggregate_id": str(self.aggregate_id),
            "organization_id": str(self.organization_id) if self.organization_id else None,
            "request_id": self.request_id,
            "occurred_at": self.occurred_at.isoformat(),
            "payload": self.payload,
        }

    @classmethod
    def from_message(cls, message: dict[str, Any]) -> EventEnvelope:
        organization_id = message.get("organization_id")
        return cls(
            event_id=UUID(message["event_id"]),
            event_type=message["event_type"],
            aggregate_type=message["aggregate_type"],
            aggregate_id=UUID(message["aggregate_id"]),
            organization_id=UUID(organization_id) if organization_id else None,
            request_id=message.get("request_id"),
            occurred_at=datetime.fromisoformat(message["occurred_at"]),
            payload=dict(message.get("payload") or {}),
        )


def add_event(
    session: Session,
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: UUID,
    payload: dict[str, Any],
    organization_id: UUID | None = None,
) -> OutboxEvent:
    """Record an event in the current transaction. It is published only if the caller commits.

    Keep payloads small and free of secrets: put IDs in them and let handlers load fresh data.
    """
    event = OutboxEvent(
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        organization_id=organization_id,
        payload=payload,
        request_id=get_request_id(),
    )
    session.add(event)
    session.flush()
    return event


def mark_event_processed(session: Session, *, event_id: UUID, handler: str) -> bool:
    """Return True the first time ``handler`` sees ``event_id``, False on every repeat.

    Call it at the start of a handler, in the same transaction as the handler's work:
    if the handler fails, the marker rolls back too and the retry will run again.
    """
    statement = (
        insert(ProcessedEvent)
        .values(event_id=event_id, handler=handler)
        .on_conflict_do_nothing(index_elements=["event_id", "handler"])
        .returning(ProcessedEvent.event_id)
    )
    return session.execute(statement).scalar_one_or_none() is not None
