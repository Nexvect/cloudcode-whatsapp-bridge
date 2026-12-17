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
from app.infrastructure.storage import get_object_storage
from app.infrastructure.tasks import AppTask
from app.modules.messaging.media import FetchOutcome, FetchResult, MediaFetcher, sweep_media
from app.modules.messaging.outbound import Deliverer, DeliveryOutcome, DeliveryResult, sweep
from app.modules.messaging.service import move_contact_conversations
from app.modules.whatsapp_accounts import CredentialVault

DELIVER_QUEUED = "messaging.deliver_queued"
DELIVER_MESSAGE = "messaging.deliver_message"
SWEEP_OUTBOUND = "messaging.sweep_outbound"
FETCH_MEDIA_REQUESTED = "messaging.fetch_media_requested"
FETCH_MEDIA = "messaging.fetch_media"
SWEEP_MEDIA = "messaging.sweep_media"
MOVE_MERGED_CONTACT = "messaging.move_merged_contact"

# Must match ``app.workers.queues.QueueName.OUTBOUND`` (modules may not import workers; a test
# checks the two stay equal).
OUTBOUND_QUEUE = "outbound"
# Same rule: must match ``QueueName.MEDIA``. Downloads are slow and must not delay replies.
MEDIA_QUEUE = "media"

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
            storage=get_object_storage(),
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


# --- received files ------------------------------------------------------------------------------


def _fetch(organization_id: UUID, media_id: UUID) -> FetchResult:
    with unit_of_work() as session:
        result = MediaFetcher(
            session,
            get_settings(),
            client=get_meta_client(),
            vault=CredentialVault(get_secret_box()),
            storage=get_object_storage(),
        ).fetch(organization_id, media_id)
    if result.outcome is FetchOutcome.RETRY and result.retry_in is not None:
        dispatch_media_fetch(organization_id, media_id, countdown=result.retry_in)
    return result


def dispatch_media_fetch(
    organization_id: UUID, media_id: UUID, *, countdown: float | None = None
) -> None:
    options: dict[str, Any] = {"queue": MEDIA_QUEUE}
    if countdown is not None:
        options["countdown"] = countdown
    fetch_media_task.apply_async(
        kwargs={"organization_id": str(organization_id), "media_id": str(media_id)}, **options
    )


@shared_task(name=FETCH_MEDIA_REQUESTED, base=AppTask)
def fetch_media_requested_task(*, envelope: dict[str, Any]) -> str | None:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return None
    return _fetch(event.organization_id, UUID(event.payload["media_id"])).outcome.value


@shared_task(name=FETCH_MEDIA, base=AppTask)
def fetch_media_task(*, organization_id: str, media_id: str) -> str:
    return _fetch(UUID(organization_id), UUID(media_id)).outcome.value


@shared_task(name=SWEEP_MEDIA, base=AppTask)
def sweep_media_task() -> int:
    """Scheduled: restart lost downloads, remove unfinished or never-sent uploads."""
    with unit_of_work() as session:
        result = sweep_media(session, get_settings())
    storage = get_object_storage()
    for key in result.to_delete:
        storage.delete(key)
    for organization_id, media_id in result.redispatch:
        dispatch_media_fetch(organization_id, media_id)
    return len(result.redispatch) + len(result.to_delete)


# --- contacts merged ------------------------------------------------------------------------------


@shared_task(name=MOVE_MERGED_CONTACT, base=AppTask)
def move_merged_contact_task(*, envelope: dict[str, Any]) -> int:
    """Two contacts were merged: their conversations now belong to the kept contact."""
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return 0
    with unit_of_work() as session:
        return move_contact_conversations(
            session,
            event.organization_id,
            from_contact_id=UUID(event.payload["merged_contact_id"]),
            to_contact_id=UUID(event.payload["kept_contact_id"]),
        )
