"""System tasks triggered by the beat schedule."""

from __future__ import annotations

from celery import shared_task

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.session import unit_of_work
from app.db.tenancy import set_platform_context
from app.infrastructure import idempotency
from app.infrastructure.outbox import EventEnvelope, relay_pending_events
from app.infrastructure.tasks import AppTask
from app.workers.event_routes import EVENT_ROUTES

logger = get_logger(__name__)


class CeleryEventPublisher:
    """Publishes an outbox event to every task subscribed to its type."""

    def publish(self, envelope: EventEnvelope) -> None:
        from app.workers.celery_app import celery_app  # noqa: PLC0415  # avoid import cycle

        routes = EVENT_ROUTES.get(envelope.event_type, ())
        if not routes:
            logger.warning("outbox.event_without_subscribers", event_type=envelope.event_type)
        for route in routes:
            celery_app.send_task(
                route.task_name,
                kwargs={"envelope": envelope.to_message()},
                queue=route.queue.value,
            )


@shared_task(name="maintenance.relay_outbox", base=AppTask)
def relay_outbox() -> int:
    settings = get_settings()
    with unit_of_work() as session:
        set_platform_context(session)  # the relay serves all tenants
        result = relay_pending_events(
            session,
            CeleryEventPublisher(),
            batch_size=settings.outbox_relay_batch_size,
            max_attempts=settings.outbox_max_attempts,
        )
    if result.published or result.retry_scheduled or result.dead:
        logger.info(
            "outbox.relay_batch",
            published=result.published,
            retry_scheduled=result.retry_scheduled,
            dead=result.dead,
        )
    return result.published


@shared_task(name="maintenance.purge_expired_idempotency_keys", base=AppTask)
def purge_expired_idempotency_keys() -> int:
    with unit_of_work() as session:
        removed = idempotency.purge_expired(session)
    logger.info("idempotency.purged", removed=removed)
    return removed
