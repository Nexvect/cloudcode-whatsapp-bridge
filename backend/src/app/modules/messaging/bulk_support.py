"""What bulk messaging (Phase 8) may read about the messages it queued.

A bulk run hands each recipient to ``submit`` and keeps the message's ID. Whether that message
then went out is this module's business, so the bulk module reads it through the summary
below instead of the messages table.

``delivery`` folds the two states of an outbound message (see ``models``) into one word:

    queued      still in our system (queued, waiting to retry, or being sent)
    accepted    Meta took it; no status webhook yet
    sent / delivered / read / failed    what Meta reported last
    not_sent    we refused or gave up before Meta had it (rejected, abandoned)
    unknown     Meta may or may not have it; a person decides (never retried by itself)
"""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from sqlalchemy import Subquery, case, select

from app.modules.messaging.models import (
    Message,
    MessageDirection,
    MessageSource,
    ProcessingState,
    ProviderStatus,
)


class Delivery(StrEnum):
    QUEUED = "queued"
    ACCEPTED = "accepted"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    NOT_SENT = "not_sent"
    UNKNOWN = "unknown"


# Still ours to send: a bulk run counts these to keep a bounded number in flight.
IN_FLIGHT = Delivery.QUEUED


def bulk_delivery_view(organization_id: UUID) -> Subquery:
    """One row per bulk message: ``message_id``, ``delivery``, ``error_code``, ``updated_at``."""
    delivery = case(
        (Message.provider_status == ProviderStatus.READ, Delivery.READ.value),
        (Message.provider_status == ProviderStatus.DELIVERED, Delivery.DELIVERED.value),
        (Message.provider_status == ProviderStatus.FAILED, Delivery.FAILED.value),
        (Message.provider_status == ProviderStatus.SENT, Delivery.SENT.value),
        (
            Message.processing_state.in_(
                [ProcessingState.QUEUED, ProcessingState.RETRY_WAIT, ProcessingState.SENDING]
            ),
            Delivery.QUEUED.value,
        ),
        (Message.processing_state == ProcessingState.ACCEPTED_BY_META, Delivery.ACCEPTED.value),
        (Message.processing_state == ProcessingState.UNKNOWN_OUTCOME, Delivery.UNKNOWN.value),
        else_=Delivery.NOT_SENT.value,
    )
    return (
        select(
            Message.id.label("message_id"),
            delivery.label("delivery"),
            Message.last_error_code.label("error_code"),
            Message.updated_at.label("updated_at"),
        )
        .where(
            Message.organization_id == organization_id,
            Message.direction == MessageDirection.OUTBOUND,
            Message.source == MessageSource.BULK_JOB,
        )
        .subquery("bulk_delivery")
    )
