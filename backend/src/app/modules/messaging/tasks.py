"""Celery entry points for sending. Thin: build dependencies, call ``outbound``.

Delivery is safe to run twice for the same message: ``Deliverer`` locks the row and only acts
on QUEUED or RETRY_WAIT messages that are due. So a duplicate task, the sweeper and a
rate-limit re-dispatch can all overlap without ever sending twice.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from celery import shared_task

from app.core.config import get_settings
from app.db.session import unit_of_work
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.meta import get_meta_client
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.rate_limit import TokenBucket
from app.infrastructure.redis import get_redis
from app.infrastructure.tasks import AppTask
from app.modules.messaging.outbound import Deliverer, DeliveryOutcome, DeliveryResult, sweep
from app.modules.whatsapp_accounts import CredentialVault

DELIVER_QUEUED = "messaging.deliver_queued"
DELIVER_MESSAGE = "messaging.deliver_message"
SWEEP_OUTBOUND = "messaging.sweep_outbound"

# Must match ``app.workers.queues.QueueName.OUTBOUND`` (modules may not import workers; a test
# checks the two stay equal).
OUTBOUND_QUEUE = "outbound"

_REDISPATCH = {DeliveryOutcome.RATE_LIMITED, DeliveryOutcome.RETRY_WAIT, DeliveryOutcome.SKIPPED}


def _deliver(organization_id: UUID, message_id: UUID) -> DeliveryResult:
    settings = get_settings()
    with unit_of_work() as session:
        result = Deliverer(
            session,
            settings,
            client=get_meta_client(),
            vault=CredentialVault(get_secret_box()),
            bucket=TokenBucket(get_redis()),
        ).deliver(organization_id, message_id)
    if result.outcome in _REDISPATCH and result.retry_in is not None:
        dispatch_delivery(organization_id, message_id, countdown=result.retry_in)
    return result


def dispatch_delivery(
    organization_id: UUID, message_id: UUID, *, countdown: float | None = None
) -> None:
    """Queue one delivery attempt. Held (paused) messages are picked up by the sweeper."""
    options: dict[str, Any] = {"queue": OUTBOUND_QUEUE}
    if countdown is not None:
        options["countdown"] = countdown
    deliver_message_task.apply_async(
        kwargs={"organization_id": str(organization_id), "message_id": str(message_id)},
        **options,
    )


@shared_task(name=DELIVER_QUEUED, base=AppTask)
def deliver_queued_task(*, envelope: dict[str, Any]) -> str | None:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return None
    return _deliver(event.organization_id, UUID(event.payload["message_id"])).outcome.value


@shared_task(name=DELIVER_MESSAGE, base=AppTask)
def deliver_message_task(*, organization_id: str, message_id: str) -> str:
    return _deliver(UUID(organization_id), UUID(message_id)).outcome.value


@shared_task(name=SWEEP_OUTBOUND, base=AppTask)
def sweep_outbound_task() -> int:
    """Scheduled: re-dispatch due work and flag sends left in SENDING by a lost worker."""
    with unit_of_work() as session:
        result = sweep(session, get_settings())
    for organization_id, message_id in result.due:
        dispatch_delivery(organization_id, message_id)
    return len(result.due)
