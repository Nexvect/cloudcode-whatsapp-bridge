"""Celery entry points for automation. Thin: build dependencies, call the engine.

A re-delivered event is harmless: each run is keyed by its event (``event_key``), so the
second delivery finds the run and does nothing.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from celery import shared_task

from app.core.config import get_settings
from app.db.session import unit_of_work
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.tasks import AppTask
from app.modules.automation.engine import Engine
from app.modules.whatsapp_accounts import CredentialVault

RUN_MESSAGE_RULES = "automation.run_message_rules"
CHECK_NO_REPLY = "automation.check_no_reply"

# Must match ``app.workers.queues.QueueName.AUTOMATION`` (a test checks the two stay equal).
AUTOMATION_QUEUE = "automation"


@shared_task(name=RUN_MESSAGE_RULES, base=AppTask)
def run_message_rules_task(*, envelope: dict[str, Any]) -> dict[str, int] | None:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return None
    payload = event.payload
    with unit_of_work() as session:
        result = Engine(
            session, get_settings(), CredentialVault(get_secret_box())
        ).on_message_received(
            event.organization_id,
            conversation_id=UUID(payload["conversation_id"]),
            message_id=UUID(payload["message_id"]),
            first_message=bool(payload.get("first_message", False)),
            reopened=bool(payload.get("reopened", False)),
        )
    return {"executed": result.executed, "skipped": result.skipped, "dry_runs": result.dry_runs}


@shared_task(name=CHECK_NO_REPLY, base=AppTask)
def check_no_reply_task() -> dict[str, int]:
    with unit_of_work() as session:
        result = Engine(session, get_settings(), CredentialVault(get_secret_box())).check_no_reply()
    return {"executed": result.executed, "skipped": result.skipped, "dry_runs": result.dry_runs}
