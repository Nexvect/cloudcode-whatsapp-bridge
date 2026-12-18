"""Celery entry points for bulk runs. Thin: build dependencies, call the runner.

Every task is safe to run twice: preparing finds the run already prepared, and a batch finds
each recipient's message by its correlation key instead of queueing a second one.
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
from app.modules.bulk.runner import Runner
from app.modules.whatsapp_accounts import CredentialVault

PREPARE_RUN_CREATED = "bulk.prepare_run_created"
PREPARE_RUN = "bulk.prepare_run"
PROCESS_BATCH = "bulk.process_batch"
TICK = "bulk.tick"

# Must match ``app.workers.queues.QueueName.BULK`` (a test checks the two stay equal).
BULK_QUEUE = "bulk"


def _runner(session: Any) -> Runner:
    return Runner(session, get_settings(), CredentialVault(get_secret_box()))


def dispatch_prepare(organization_id: UUID, run_id: UUID) -> None:
    prepare_run_task.apply_async(
        kwargs={"organization_id": str(organization_id), "run_id": str(run_id)}, queue=BULK_QUEUE
    )


def dispatch_batch(organization_id: UUID, run_id: UUID) -> None:
    process_batch_task.apply_async(
        kwargs={"organization_id": str(organization_id), "run_id": str(run_id)}, queue=BULK_QUEUE
    )


def _prepare(organization_id: UUID, run_id: UUID) -> str | None:
    with unit_of_work() as session:
        result = _runner(session).prepare(organization_id, run_id)
    if result.status is not None and result.status.value == "queued":
        dispatch_batch(organization_id, run_id)  # start now instead of at the next tick
    return result.status.value if result.status else None


@shared_task(name=PREPARE_RUN_CREATED, base=AppTask)
def prepare_run_created_task(*, envelope: dict[str, Any]) -> str | None:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return None
    return _prepare(event.organization_id, UUID(event.payload["run_id"]))


@shared_task(name=PREPARE_RUN, base=AppTask)
def prepare_run_task(*, organization_id: str, run_id: str) -> str | None:
    return _prepare(UUID(organization_id), UUID(run_id))


@shared_task(name=PROCESS_BATCH, base=AppTask)
def process_batch_task(*, organization_id: str, run_id: str) -> dict[str, Any]:
    with unit_of_work() as session:
        result = _runner(session).process_batch(UUID(organization_id), UUID(run_id))
    if result.more:
        dispatch_batch(UUID(organization_id), UUID(run_id))
    return {
        "status": result.status.value if result.status else None,
        "submitted": result.submitted,
        "failed": result.failed,
        "held": result.held,
    }


@shared_task(name=TICK, base=AppTask)
def tick_task() -> int:
    """Scheduled: give every run that needs a step its next batch (or its preparation)."""
    with unit_of_work() as session:
        due = _runner(session).due_runs()
    for run in due:
        if run.prepare:
            dispatch_prepare(run.organization_id, run.run_id)
        else:
            dispatch_batch(run.organization_id, run.run_id)
    return len(due)
