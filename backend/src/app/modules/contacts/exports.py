"""CSV contact export (spec 14; roadmap Phase 5).

* The request saves the filters and the time (``snapshot_at``); contacts created after that are
  left out, so the file matches what the person was looking at when they asked.
* A bulk worker writes the file. Every cell goes through ``csv_io.neutralize``, so a name like
  ``=HYPERLINK(...)`` opens in a spreadsheet as text, never as a formula.
* The file is kept for ``contacts_export_retention_seconds`` and fetched through a short-lived,
  audited download link. The sweeper deletes expired files.
* Columns: the export can be imported again as is (phone numbers, tags separated by ``;``,
  custom fields under their keys).
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import IO
from uuid import UUID

import structlog
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure import outbox
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.storage import ObjectStorage, tenant_key
from app.modules.contacts.csv_io import CsvWriter
from app.modules.contacts.events import EXPORT_REQUESTED
from app.modules.contacts.exceptions import ExportJobNotFoundError, ExportNotReadyError
from app.modules.contacts.models import (
    Contact,
    ContactCustomFieldValue,
    ContactPhoneNumber,
    ExportJob,
    ExportState,
)
from app.modules.contacts.records import FieldDefinitions, filtered_contacts, tags_by_contact
from app.modules.contacts.schemas import ContactFilter

logger = structlog.get_logger(__name__)

AREA = "contact_exports"
CONTENT_TYPE = "text/csv"
BATCH = 1_000
LINK_SECONDS = 300
FIXED_COLUMNS = [
    "id",
    "display_name",
    "email",
    "status",
    "phone",
    "other_phones",
    "opt_in_status",
    "tags",
    "created_at",
]


def request_export(
    session: Session, organization_id: UUID, filters: ContactFilter, *, actor: AuditActor
) -> ExportJob:
    job = ExportJob(
        organization_id=organization_id,
        state=ExportState.QUEUED,
        filters=filters.model_dump(mode="json", exclude_none=True),
        snapshot_at=utcnow(),
        created_by_user_id=actor.user_id,
    )
    session.add(job)
    session.flush()
    outbox.add_event(
        session,
        event_type=EXPORT_REQUESTED,
        aggregate_type="contact_export",
        aggregate_id=job.id,
        organization_id=organization_id,
        payload={"export_id": str(job.id)},
    )
    record_audit(
        session,
        actor=actor,
        action="contacts.export_requested",
        organization_id=organization_id,
        entity_type="contact_export",
        entity_id=job.id,
        summary={"filters": job.filters},
    )
    session.commit()
    return job


def get_export(session: Session, organization_id: UUID, job_id: UUID) -> ExportJob:
    job = session.scalars(
        select(ExportJob).where(
            ExportJob.organization_id == organization_id, ExportJob.id == job_id
        )
    ).one_or_none()
    if job is None:
        raise ExportJobNotFoundError
    return job


def list_exports(session: Session, organization_id: UUID, page: PageParams) -> Page[ExportJob]:
    query = select(ExportJob).where(ExportJob.organization_id == organization_id)
    if page.after is not None:
        query = query.where(ExportJob.id < page.after)
    rows = list(session.scalars(query.order_by(ExportJob.id.desc()).limit(page.limit + 1)))
    has_more = len(rows) > page.limit
    rows = rows[: page.limit]
    return Page(items=rows, next_cursor=rows[-1].id if has_more and rows else None)


@dataclass(frozen=True, slots=True)
class Link:
    url: str
    expires_at: datetime


def download_link(
    session: Session,
    storage: ObjectStorage,
    organization_id: UUID,
    job_id: UUID,
    *,
    actor: AuditActor,
) -> Link:
    job = get_export(session, organization_id, job_id)
    now = utcnow()
    if (
        job.state is not ExportState.COMPLETED
        or job.storage_key is None
        or (job.expires_at is not None and job.expires_at <= now)
    ):
        raise ExportNotReadyError(details={"state": job.state.value})
    filename = f"contacts-{job.snapshot_at:%Y%m%d-%H%M}.csv"
    url = storage.download_url(
        job.storage_key, expires_in=LINK_SECONDS, filename=filename, content_type=CONTENT_TYPE
    )
    record_audit(
        session,
        actor=actor,
        action="contacts.export_downloaded",
        organization_id=organization_id,
        entity_type="contact_export",
        entity_id=job.id,
        summary={"rows": job.row_count},
    )
    session.commit()
    return Link(url=url, expires_at=now + timedelta(seconds=LINK_SECONDS))


# --- the worker --------------------------------------------------------------------------------


class ExportOutcome(StrEnum):
    COMPLETED = "completed"
    SKIPPED = "skipped"


def _batches(session: Session, organization_id: UUID, job: ExportJob) -> Iterator[list[Contact]]:
    filters = ContactFilter.model_validate(job.filters)
    base = filtered_contacts(organization_id, filters).where(Contact.created_at <= job.snapshot_at)
    after: UUID | None = None
    while True:
        query = base if after is None else base.where(Contact.id > after)
        batch = list(session.scalars(query.order_by(Contact.id).limit(BATCH)))
        if not batch:
            return
        yield batch
        after = batch[-1].id


def write_csv(session: Session, organization_id: UUID, job: ExportJob, target: IO[bytes]) -> int:
    definitions = sorted(
        FieldDefinitions.load(session, organization_id).by_key.values(), key=lambda d: d.key
    )
    writer = CsvWriter(target)
    writer.write(FIXED_COLUMNS + [definition.key for definition in definitions])
    count = 0
    for batch in _batches(session, organization_id, job):
        ids = [contact.id for contact in batch]
        phones: dict[UUID, list[ContactPhoneNumber]] = {contact_id: [] for contact_id in ids}
        for phone in session.scalars(
            select(ContactPhoneNumber)
            .where(
                ContactPhoneNumber.organization_id == organization_id,
                ContactPhoneNumber.contact_id.in_(ids),
            )
            .order_by(ContactPhoneNumber.is_primary.desc(), ContactPhoneNumber.id)
        ):
            phones[phone.contact_id].append(phone)
        tags = tags_by_contact(session, organization_id, ids)
        values: dict[tuple[UUID, UUID], str] = {
            (row.contact_id, row.definition_id): row.value
            for row in session.scalars(
                select(ContactCustomFieldValue).where(
                    ContactCustomFieldValue.organization_id == organization_id,
                    ContactCustomFieldValue.contact_id.in_(ids),
                )
            )
        }
        for contact in batch:
            numbers = phones[contact.id]
            first = numbers[0] if numbers else None
            writer.write(
                [
                    str(contact.id),
                    contact.display_name or "",
                    contact.email or "",
                    contact.status.value,
                    first.e164 if first else "",
                    "; ".join(phone.e164 for phone in numbers[1:]),
                    first.opt_in_status.value if first else "",
                    "; ".join(tag.name for tag in tags.get(contact.id, [])),
                    contact.created_at.isoformat(),
                    *[values.get((contact.id, definition.id), "") for definition in definitions],
                ]
            )
            count += 1
    writer.detach()
    return count


class ExportRunner:
    def __init__(self, session: Session, settings: Settings, storage: ObjectStorage) -> None:
        self.session = session
        self.settings = settings
        self.storage = storage

    def run(self, organization_id: UUID, job_id: UUID) -> ExportOutcome:
        bind_tenant(self.session, organization_id)
        job = self.session.scalars(
            select(ExportJob)
            .where(ExportJob.organization_id == organization_id, ExportJob.id == job_id)
            .with_for_update()
        ).one_or_none()
        if job is None or job.state not in (ExportState.QUEUED, ExportState.RUNNING):
            return ExportOutcome.SKIPPED
        job.state = ExportState.RUNNING
        job.updated_at = utcnow()
        self.session.commit()

        key = tenant_key(organization_id, AREA, job_id)
        with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as file:
            rows = write_csv(self.session, organization_id, job, file)
            size = file.tell()
            file.seek(0)
            self.storage.put(
                key, file, size=size, content_type=CONTENT_TYPE
            )  # transient errors retry

        job = self.session.scalars(
            select(ExportJob)
            .where(ExportJob.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()
        now = utcnow()
        job.state = ExportState.COMPLETED
        job.storage_key = key
        job.size_bytes = size
        job.row_count = rows
        job.finished_at = now
        job.expires_at = now + timedelta(seconds=self.settings.contacts_export_retention_seconds)
        self.session.commit()
        logger.info("contacts.export_completed", export_id=str(job_id), rows=rows)
        return ExportOutcome.COMPLETED


@dataclass(frozen=True, slots=True)
class ExportSweepResult:
    redispatch: list[tuple[UUID, UUID]]
    to_delete: list[str]


def sweep_exports(session: Session, settings: Settings, *, limit: int = 200) -> ExportSweepResult:
    """Platform job: expire old files (the caller deletes them after commit) and restart jobs a
    lost worker left behind."""
    now = utcnow()
    stale = now - timedelta(seconds=settings.contacts_job_stale_after_seconds)
    with platform_scope(session):
        expired = list(
            session.execute(
                select(ExportJob.id, ExportJob.storage_key)
                .where(ExportJob.state == ExportState.COMPLETED, ExportJob.expires_at <= now)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
        )
        if expired:
            session.execute(
                update(ExportJob)
                .where(ExportJob.id.in_([row[0] for row in expired]))
                .values(state=ExportState.EXPIRED, storage_key=None)
            )
        redispatch = session.execute(
            select(ExportJob.organization_id, ExportJob.id)
            .where(
                ExportJob.state.in_([ExportState.QUEUED, ExportState.RUNNING]),
                ExportJob.updated_at < stale,
            )
            .order_by(ExportJob.updated_at)
            .limit(limit)
        ).all()
    session.commit()
    return ExportSweepResult(
        redispatch=[(row[0], row[1]) for row in redispatch],
        to_delete=[row[1] for row in expired if row[1]],
    )
