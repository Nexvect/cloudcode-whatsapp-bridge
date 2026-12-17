"""Transactional outbox: reliable "do this in the background" without losing work."""

from app.infrastructure.outbox.models import OutboxEvent, OutboxStatus, ProcessedEvent
from app.infrastructure.outbox.relay import EventPublisher, RelayResult, relay_pending_events
from app.infrastructure.outbox.service import EventEnvelope, add_event, mark_event_processed

__all__ = [
    "EventEnvelope",
    "EventPublisher",
    "OutboxEvent",
    "OutboxStatus",
    "ProcessedEvent",
    "RelayResult",
    "add_event",
    "mark_event_processed",
    "relay_pending_events",
]
