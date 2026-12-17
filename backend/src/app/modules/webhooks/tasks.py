"""Celery entry point for webhook processing (``webhooks`` queue)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from celery import shared_task

from app.db.session import unit_of_work
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.tasks import AppTask
from app.modules.messaging import StatusTargetNotFoundError
from app.modules.webhooks.processor import mark_failed, process_webhook_event

PROCESS_WEBHOOK_EVENT = "webhooks.process_event"


@shared_task(name=PROCESS_WEBHOOK_EVENT, base=AppTask, bind=True)
def process_webhook_event_task(self: AppTask, *, envelope: dict[str, Any]) -> str:
    event = EventEnvelope.from_message(envelope)
    webhook_event_id = UUID(event.payload["webhook_event_id"])
    try:
        with unit_of_work() as session:
            return process_webhook_event(session, webhook_event_id).value
    except StatusTargetNotFoundError:
        # A status raced the send result. AppTask retries it; on the last try, give up.
        if self.request.retries >= self.max_retries:
            with unit_of_work() as session:
                mark_failed(session, webhook_event_id, "status_target_not_found")
        raise
