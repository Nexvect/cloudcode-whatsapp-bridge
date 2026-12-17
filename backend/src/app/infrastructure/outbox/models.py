"""Tables for the transactional outbox and idempotent event consumers."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base, UUIDPrimaryKeyMixin, str_enum_column_type


class OutboxStatus(StrEnum):
    PENDING = "pending"  # waiting to be handed to the broker
    PUBLISHED = "published"  # handed to the broker at least once
    DEAD = "dead"  # gave up after max attempts; needs an operator (review + replay)


class OutboxEvent(UUIDPrimaryKeyMixin, Base):
    """A durable "this happened, please tell the workers" record.

    Written in the SAME transaction as the business change, so the change and the intent to
    publish are committed together or not at all (spec section 4.3, rule 3).
    """

    __tablename__ = "outbox_events"

    event_type: Mapped[str] = mapped_column(String(100))
    aggregate_type: Mapped[str] = mapped_column(String(100))
    aggregate_id: Mapped[UUID]
    organization_id: Mapped[UUID | None] = mapped_column(index=True)
    payload: Mapped[dict[str, object]]
    request_id: Mapped[str | None] = mapped_column(String(128))

    status: Mapped[OutboxStatus] = mapped_column(
        str_enum_column_type(OutboxStatus, "outbox_status"), default=OutboxStatus.PENDING
    )
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    published_at: Mapped[datetime | None]

    __table_args__ = (
        # The relay only ever looks for due, pending events: index exactly that (partial index).
        Index(
            "ix_outbox_events_due",
            "next_attempt_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )


class ProcessedEvent(Base):
    """Remembers which handler already processed which event (the "idempotent consumer").

    Delivery is at-least-once: the same event can reach a handler twice (relay crash after
    publishing, worker crash before acknowledging). Handlers record the event here in the same
    transaction as their own work; the primary key makes a second attempt a no-op.
    """

    __tablename__ = "processed_events"

    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    handler: Mapped[str] = mapped_column(String(200), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
