"""Celery entry points for notifications. Thin: open a transaction, call the real function."""

from __future__ import annotations

from typing import Any

from celery import shared_task

from app.core.config import get_settings
from app.db.session import unit_of_work
from app.infrastructure.email import get_email_sender
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.tasks import AppTask
from app.modules.notifications.consumers import (
    ON_AUTOMATION_NOTIFY,
    ON_BULK_RUN_AUTO_PAUSED,
    ON_CONNECTION_NEEDS_ATTENTION,
    ON_CONVERSATION_ASSIGNED,
    SEND_NOTIFICATION_EMAIL,
    on_automation_notify,
    on_bulk_run_auto_paused,
    on_connection_needs_attention,
    on_conversation_assigned,
    send_notification_email,
)


@shared_task(name=ON_CONVERSATION_ASSIGNED, base=AppTask)
def on_conversation_assigned_task(*, envelope: dict[str, Any]) -> int:
    with unit_of_work() as session:
        return on_conversation_assigned(session, EventEnvelope.from_message(envelope))


@shared_task(name=ON_AUTOMATION_NOTIFY, base=AppTask)
def on_automation_notify_task(*, envelope: dict[str, Any]) -> int:
    with unit_of_work() as session:
        return on_automation_notify(session, EventEnvelope.from_message(envelope))


@shared_task(name=ON_BULK_RUN_AUTO_PAUSED, base=AppTask)
def on_bulk_run_auto_paused_task(*, envelope: dict[str, Any]) -> int:
    with unit_of_work() as session:
        return on_bulk_run_auto_paused(session, EventEnvelope.from_message(envelope))


@shared_task(name=ON_CONNECTION_NEEDS_ATTENTION, base=AppTask)
def on_connection_needs_attention_task(*, envelope: dict[str, Any]) -> int:
    with unit_of_work() as session:
        return on_connection_needs_attention(session, EventEnvelope.from_message(envelope))


@shared_task(name=SEND_NOTIFICATION_EMAIL, base=AppTask)
def send_notification_email_task(*, envelope: dict[str, Any]) -> bool:
    with unit_of_work() as session:
        return send_notification_email(
            session,
            EventEnvelope.from_message(envelope),
            settings=get_settings(),
            sender=get_email_sender(),
        )
