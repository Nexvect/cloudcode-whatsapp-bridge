"""Bulk messaging endpoints: jobs, the eligibility preview, runs and the run monitor.

Jobs, the preview and steering runs need ``bulk.manage`` (admins and managers); reading runs
needs ``bulk.reports.read`` (admins and managers). Agents have neither.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.infrastructure.web.dependencies import AppSettings, DbSession, IdempotencyKey
from app.modules.bulk.models import RecipientState, RunStatus
from app.modules.bulk.schemas import (
    JobActivate,
    JobClone,
    JobCreate,
    JobRead,
    JobUpdate,
    JobVersionRead,
    PreviewRequest,
    PreviewResult,
    RecipientRead,
    RunCreate,
    RunEventRead,
    RunRead,
    RunSummary,
)
from app.modules.bulk.service import BulkService
from app.modules.identity import OrgAccess, Permission, require_org_access
from app.modules.messaging import Delivery

router = APIRouter(prefix="/organizations/{organization_id}/bulk", tags=["bulk"])

BulkManage = Annotated[OrgAccess, Depends(require_org_access(Permission.BULK_MANAGE))]
BulkReports = Annotated[OrgAccess, Depends(require_org_access(Permission.BULK_REPORTS_READ))]


def _page(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50, after: UUID | None = None
) -> PageParams:
    return PageParams(limit=limit, after=after)


Paging = Annotated[PageParams, Depends(_page)]


def _service(access: OrgAccess, session: DbSession, settings: AppSettings) -> BulkService:
    return BulkService(session, settings, access.organization_id)


# --- jobs ----------------------------------------------------------------------------------------


@router.get("/jobs", summary="List bulk jobs, newest first")
def list_jobs(
    access: BulkManage, session: DbSession, settings: AppSettings, include_archived: bool = False
) -> list[JobRead]:
    return _service(access, session, settings).list_jobs(include_archived=include_archived)


@router.post("/jobs", status_code=status.HTTP_201_CREATED, summary="Create a job (as a draft)")
def create_job(
    body: JobCreate, access: BulkManage, session: DbSession, settings: AppSettings
) -> JobRead:
    return _service(access, session, settings).create_job(body, actor=access.audit_actor)


@router.get("/jobs/{job_id}", summary="Get a job with its latest settings")
def get_job(job_id: UUID, access: BulkManage, session: DbSession, settings: AppSettings) -> JobRead:
    return _service(access, session, settings).get_job(job_id)


@router.patch(
    "/jobs/{job_id}",
    summary="Change a job (send the revision you last read)",
    description="New settings become a new version. Runs that already started are not changed.",
)
def update_job(
    job_id: UUID, body: JobUpdate, access: BulkManage, session: DbSession, settings: AppSettings
) -> JobRead:
    return _service(access, session, settings).update_job(job_id, body, actor=access.audit_actor)


@router.post("/jobs/{job_id}/activate", summary="Make a draft job ready to run")
def activate_job(
    job_id: UUID, body: JobActivate, access: BulkManage, session: DbSession, settings: AppSettings
) -> JobRead:
    return _service(access, session, settings).activate_job(
        job_id, body.revision, actor=access.audit_actor
    )


@router.delete(
    "/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete (archive) a job"
)
def archive_job(
    job_id: UUID, access: BulkManage, session: DbSession, settings: AppSettings
) -> None:
    _service(access, session, settings).archive_job(job_id, actor=access.audit_actor)


@router.post(
    "/jobs/{job_id}/clone",
    status_code=status.HTTP_201_CREATED,
    summary="Copy a job's latest settings into a new draft",
)
def clone_job(
    job_id: UUID, body: JobClone, access: BulkManage, session: DbSession, settings: AppSettings
) -> JobRead:
    return _service(access, session, settings).clone_job(job_id, body, actor=access.audit_actor)


@router.get("/jobs/{job_id}/versions", summary="Every saved version of a job's settings")
def list_versions(
    job_id: UUID, access: BulkManage, session: DbSession, settings: AppSettings
) -> list[JobVersionRead]:
    return _service(access, session, settings).list_versions(job_id)


@router.post("/preview", summary="Who these settings would reach now (changes nothing)")
def preview(
    body: PreviewRequest, access: BulkManage, session: DbSession, settings: AppSettings
) -> PreviewResult:
    return _service(access, session, settings).preview(body.definition)


# --- runs ----------------------------------------------------------------------------------------


@router.post(
    "/jobs/{job_id}/runs",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a run of the job's latest version",
    description="The run freezes its recipients, template and sender number. Send an "
    "Idempotency-Key header so a retried request cannot start a second run.",
)
def create_run(  # FastAPI dependencies
    job_id: UUID,
    body: RunCreate,
    response: Response,
    access: BulkManage,
    session: DbSession,
    settings: AppSettings,
    idempotency_key: IdempotencyKey,
) -> RunRead:
    run, created = _service(access, session, settings).create_run(
        job_id,
        body,
        actor=access.audit_actor,
        idempotency_key=idempotency_key,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    return run


@router.get("/runs", summary="Run history, newest first")
def list_runs(  # FastAPI dependencies
    access: BulkReports,
    session: DbSession,
    settings: AppSettings,
    paging: Paging,
    job_id: UUID | None = None,
    status: RunStatus | None = None,
) -> Page[RunSummary]:
    return _service(access, session, settings).list_runs(paging, job_id=job_id, status=status)


@router.get("/runs/{run_id}", summary="A run with its progress")
def get_run(
    run_id: UUID, access: BulkReports, session: DbSession, settings: AppSettings
) -> RunRead:
    return _service(access, session, settings).get_run(run_id)


@router.get("/runs/{run_id}/recipients", summary="A run's recipients in send order")
def list_recipients(  # FastAPI dependencies
    run_id: UUID,
    access: BulkReports,
    session: DbSession,
    settings: AppSettings,
    paging: Paging,
    state: RecipientState | None = None,
    delivery: Delivery | None = None,
) -> Page[RecipientRead]:
    return _service(access, session, settings).list_recipients(
        run_id, paging, state=state, delivery=delivery
    )


@router.get("/runs/{run_id}/events", summary="What happened to a run, oldest first")
def list_run_events(
    run_id: UUID, access: BulkReports, session: DbSession, settings: AppSettings
) -> list[RunEventRead]:
    return _service(access, session, settings).list_run_events(run_id)


@router.post("/runs/{run_id}/pause", summary="Pause before the next batch")
def pause_run(
    run_id: UUID, access: BulkManage, session: DbSession, settings: AppSettings
) -> RunRead:
    return _service(access, session, settings).pause_run(run_id, actor=access.audit_actor)


@router.post("/runs/{run_id}/resume", summary="Resume a paused run")
def resume_run(
    run_id: UUID, access: BulkManage, session: DbSession, settings: AppSettings
) -> RunRead:
    return _service(access, session, settings).resume_run(run_id, actor=access.audit_actor)


@router.post("/runs/{run_id}/cancel", summary="Stop the run; nobody else gets the message")
def cancel_run(
    run_id: UUID, access: BulkManage, session: DbSession, settings: AppSettings
) -> RunRead:
    return _service(access, session, settings).cancel_run(run_id, actor=access.audit_actor)
