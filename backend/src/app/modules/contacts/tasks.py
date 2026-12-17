"""Celery entry points for CSV imports and exports. Thin: build dependencies, call the runner.

Both runners are safe to start twice: they lock the job row and only act on jobs that are
queued or running, and an import resumes after its last saved chunk. A Redis lock keeps two
workers from interleaving chunks of the same import.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from celery import shared_task

from app.core.config import get_settings
from app.db.session import unit_of_work
from app.infrastructure.locks import redis_lock
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.redis import get_redis
from app.infrastructure.storage import get_object_storage
from app.infrastructure.tasks import AppTask
from app.modules.contacts.exports import ExportRunner, sweep_exports
from app.modules.contacts.imports import ImportRunner, sweep_imports

RUN_IMPORT_QUEUED = "contacts.run_import_queued"
RUN_IMPORT = "contacts.run_import"
RUN_EXPORT_REQUESTED = "contacts.run_export_requested"
RUN_EXPORT = "contacts.run_export"
SWEEP_JOBS = "contacts.sweep_jobs"

# Must match ``app.workers.queues.QueueName.BULK`` (modules may not import workers; a test
# checks the two stay equal). Big files must not delay replies to customers.
BULK_QUEUE = "bulk"
_LOCK_SECONDS = 15 * 60


def _run_import(organization_id: UUID, import_id: UUID) -> str:
    settings = get_settings()
    storage = get_object_storage()
    with redis_lock(
        get_redis(), f"contacts:import:{import_id}", ttl_seconds=_LOCK_SECONDS
    ) as acquired:
        if not acquired:
            return "locked"  # another worker has it; the sweeper restarts it if that one dies
        with unit_of_work() as session:
            result = ImportRunner(session, settings, storage).run(organization_id, import_id)
    if result.delete_key is not None:
        storage.delete(result.delete_key)  # the upload holds customers' details: keep it no longer
    return result.outcome.value


def _run_export(organization_id: UUID, export_id: UUID) -> str:
    with unit_of_work() as session:
        return (
            ExportRunner(session, get_settings(), get_object_storage())
            .run(organization_id, export_id)
            .value
        )


def dispatch_import(organization_id: UUID, import_id: UUID) -> None:
    run_import_task.apply_async(
        kwargs={"organization_id": str(organization_id), "import_id": str(import_id)},
        queue=BULK_QUEUE,
    )


def dispatch_export(organization_id: UUID, export_id: UUID) -> None:
    run_export_task.apply_async(
        kwargs={"organization_id": str(organization_id), "export_id": str(export_id)},
        queue=BULK_QUEUE,
    )


@shared_task(name=RUN_IMPORT_QUEUED, base=AppTask)
def run_import_queued_task(*, envelope: dict[str, Any]) -> str | None:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return None
    return _run_import(event.organization_id, UUID(event.payload["import_id"]))


@shared_task(name=RUN_IMPORT, base=AppTask)
def run_import_task(*, organization_id: str, import_id: str) -> str:
    return _run_import(UUID(organization_id), UUID(import_id))


@shared_task(name=RUN_EXPORT_REQUESTED, base=AppTask)
def run_export_requested_task(*, envelope: dict[str, Any]) -> str | None:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return None
    return _run_export(event.organization_id, UUID(event.payload["export_id"]))


@shared_task(name=RUN_EXPORT, base=AppTask)
def run_export_task(*, organization_id: str, export_id: str) -> str:
    return _run_export(UUID(organization_id), UUID(export_id))


@shared_task(name=SWEEP_JOBS, base=AppTask)
def sweep_jobs_task() -> int:
    """Scheduled: restart jobs a lost worker left behind, delete expired or abandoned files."""
    settings = get_settings()
    with unit_of_work() as session:
        import_result = sweep_imports(session, settings)
        export_result = sweep_exports(session, settings)
    storage = get_object_storage()
    for key in import_result.to_delete + export_result.to_delete:
        storage.delete(key)
    for organization_id, import_id in import_result.redispatch:
        dispatch_import(organization_id, import_id)
    for organization_id, export_id in export_result.redispatch:
        dispatch_export(organization_id, export_id)
    return len(import_result.redispatch) + len(export_result.redispatch)
