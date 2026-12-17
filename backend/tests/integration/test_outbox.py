"""Outbox relay and idempotent consumer behaviour against a real database."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.infrastructure.outbox import (
    EventEnvelope,
    OutboxEvent,
    OutboxStatus,
    add_event,
    relay_pending_events,
)
from app.modules.organizations.service import handle_organization_created

pytestmark = pytest.mark.integration


class RecordingPublisher:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.published: list[EventEnvelope] = []

    def publish(self, envelope: EventEnvelope) -> None:
        if self.fail:
            raise ConnectionError("broker down")
        self.published.append(envelope)


def make_event(session: Session, **overrides: Any) -> OutboxEvent:
    event = add_event(
        session,
        event_type="organization.created",
        aggregate_type="organization",
        aggregate_id=uuid4(),
        payload={"hello": "world"},
    )
    for name, value in overrides.items():
        setattr(event, name, value)
    session.flush()
    return event


def test_publishes_due_events(db_session: Session) -> None:
    event = make_event(db_session)
    publisher = RecordingPublisher()

    result = relay_pending_events(db_session, publisher, batch_size=10, max_attempts=3)

    assert result.published == 1
    assert [envelope.event_id for envelope in publisher.published] == [event.id]
    assert event.status is OutboxStatus.PUBLISHED
    assert event.published_at is not None


def test_skips_events_that_are_not_due_yet(db_session: Session) -> None:
    make_event(db_session, next_attempt_at=utcnow() + timedelta(minutes=5))
    result = relay_pending_events(db_session, RecordingPublisher(), batch_size=10, max_attempts=3)
    assert result.published == 0


def test_failure_schedules_a_retry_with_backoff(db_session: Session) -> None:
    event = make_event(db_session)
    now = utcnow()

    result = relay_pending_events(
        db_session, RecordingPublisher(fail=True), batch_size=10, max_attempts=3, now=now
    )

    assert result.retry_scheduled == 1
    assert event.status is OutboxStatus.PENDING
    assert event.attempts == 1
    assert event.next_attempt_at == now + timedelta(seconds=2)
    assert event.last_error == "ConnectionError"  # type only: messages may hold credentials


def test_gives_up_after_max_attempts(db_session: Session) -> None:
    event = make_event(db_session, attempts=2)
    result = relay_pending_events(
        db_session, RecordingPublisher(fail=True), batch_size=10, max_attempts=3
    )
    assert result.dead == 1
    assert event.status is OutboxStatus.DEAD


def test_handler_processes_each_event_only_once(db_session: Session) -> None:
    envelope = EventEnvelope.from_event(make_event(db_session))

    assert handle_organization_created(db_session, envelope) is True
    assert handle_organization_created(db_session, envelope) is False  # duplicate delivery
