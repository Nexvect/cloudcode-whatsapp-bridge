"""Managing bulk jobs, the eligibility preview, starting runs and steering them.

A job's settings are checked twice when saved: their shape (``definition.JobDefinition``) and
what they point at (the sender number, template, tags and custom fields must belong to this
organization). Whether the template can be sent and fits the variables is checked when the
job is activated, when an active job's settings change, and again when a run starts.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.outbox import add_event
from app.modules.bulk.definition import JobDefinition
from app.modules.bulk.eligibility import resolve
from app.modules.bulk.events import RUN_CREATED
from app.modules.bulk.exceptions import (
    IdempotencyKeyReusedError,
    JobArchivedError,
    JobInvalidError,
    JobNotActiveError,
    JobNotFoundError,
    JobRevisionConflictError,
    RunAlreadyActiveError,
    RunCannotStartError,
    RunNotFoundError,
    RunStateConflictError,
)
from app.modules.bulk.models import (
    ACTIVE_RUN_STATUSES,
    BulkJob,
    BulkJobVersion,
    BulkRun,
    BulkRunEvent,
    BulkRunRecipient,
    JobStatus,
    RecipientState,
    RunStatus,
)
from app.modules.bulk.runner import cancel_pending, record_run_event
from app.modules.bulk.schemas import (
    PREVIEW_SAMPLE_SIZE,
    JobClone,
    JobCreate,
    JobRead,
    JobUpdate,
    JobVersionRead,
    PreviewExcluded,
    PreviewRecipient,
    PreviewResult,
    RecipientRead,
    RunCreate,
    RunEventRead,
    RunProgress,
    RunRead,
    RunSummary,
)
from app.modules.contacts import active_custom_field_keys, contact_names, existing_tag_ids
from app.modules.messaging import Delivery, bulk_delivery_view
from app.modules.whatsapp_accounts import (
    TemplateNotUsableError,
    capture_template_snapshot,
    existing_phone_number_ids,
    existing_template_ids,
    get_sendable_template,
    quality_rank,
    sender_number_info,
    template_content_hash,
    template_snapshot,
)

# A run cannot be scheduled further ahead than this: templates and audiences go stale.
MAX_SCHEDULE_AHEAD = timedelta(days=30)
_RED = quality_rank("RED")


def _body_text(content: dict[str, Any]) -> str | None:
    for component in content.get("components") or []:
        if str(component.get("type", "")).upper() == "BODY":
            return str(component.get("text") or "") or None
    return None


class BulkService:
    def __init__(self, session: Session, settings: Settings, organization_id: UUID) -> None:
        self.session = session
        self.settings = settings
        self.organization_id = organization_id

    # --- jobs ----------------------------------------------------------------------------------

    def list_jobs(self, *, include_archived: bool = False) -> list[JobRead]:
        query = select(BulkJob).where(BulkJob.organization_id == self.organization_id)
        if not include_archived:
            query = query.where(BulkJob.status != JobStatus.ARCHIVED)
        jobs = list(self.session.scalars(query.order_by(BulkJob.created_at.desc(), BulkJob.id)))
        return self._job_reads(jobs)

    def get_job(self, job_id: UUID) -> JobRead:
        return self._job_reads([self._job(job_id)])[0]

    def create_job(self, body: JobCreate, *, actor: AuditActor) -> JobRead:
        self._check_references(body.definition)
        job = BulkJob(
            organization_id=self.organization_id,
            name=body.name,
            description=body.description or None,
            status=JobStatus.DRAFT,
            latest_version=1,
            revision=1,
            created_by_user_id=actor.user_id,
            updated_by_user_id=actor.user_id,
        )
        self.session.add(job)
        self.session.flush()
        self._add_version(job, 1, body.definition, actor)
        self._audit(actor, "bulk.job_created", job, {"name": job.name, "version": 1})
        self.session.commit()
        return self.get_job(job.id)

    def update_job(self, job_id: UUID, body: JobUpdate, *, actor: AuditActor) -> JobRead:
        job = self._job(job_id, lock=True)
        self._check_editable(job, body.revision)
        changed: dict[str, Any] = {}
        if body.name is not None and body.name != job.name:
            job.name = body.name
            changed["name"] = body.name
        if "description" in body.model_fields_set and (body.description or None) != job.description:
            job.description = body.description or None
            changed["description"] = True
        if body.definition is not None and body.definition != self._latest_definition(job):
            self._check_references(body.definition)
            if job.status is JobStatus.ACTIVE:
                self._require_sendable(body.definition, JobInvalidError)
            job.latest_version += 1
            self._add_version(job, job.latest_version, body.definition, actor)
            changed["version"] = job.latest_version
        if changed:
            job.revision += 1
            job.updated_by_user_id = actor.user_id
            self._audit(actor, "bulk.job_updated", job, changed)
            self.session.commit()
        else:
            self.session.rollback()
        return self.get_job(job_id)

    def activate_job(self, job_id: UUID, revision: int, *, actor: AuditActor) -> JobRead:
        job = self._job(job_id, lock=True)
        self._check_editable(job, revision)
        if job.status is JobStatus.DRAFT:
            self._require_sendable(self._latest_definition(job), JobInvalidError)
            job.status = JobStatus.ACTIVE
            job.revision += 1
            job.updated_by_user_id = actor.user_id
            self._audit(actor, "bulk.job_activated", job, {"version": job.latest_version})
            self.session.commit()
        else:
            self.session.rollback()
        return self.get_job(job_id)

    def archive_job(self, job_id: UUID, *, actor: AuditActor) -> None:
        job = self._job(job_id, lock=True)
        if job.status is JobStatus.ARCHIVED:
            self.session.rollback()
            return
        if self._active_run_id(job.id) is not None:
            raise RunAlreadyActiveError(details={"reason": "finish_or_cancel_the_run_first"})
        job.status = JobStatus.ARCHIVED
        job.archived_at = utcnow()
        job.revision += 1
        job.updated_by_user_id = actor.user_id
        self._audit(actor, "bulk.job_archived", job, {"name": job.name})
        self.session.commit()

    def clone_job(self, job_id: UUID, body: JobClone, *, actor: AuditActor) -> JobRead:
        source = self._job(job_id)
        definition = self._latest_definition(source)
        name = body.name or f"Copy of {source.name}"[:100]
        clone = BulkJob(
            organization_id=self.organization_id,
            name=name,
            description=source.description,
            status=JobStatus.DRAFT,
            latest_version=1,
            revision=1,
            cloned_from_job_id=source.id,
            created_by_user_id=actor.user_id,
            updated_by_user_id=actor.user_id,
        )
        self.session.add(clone)
        self.session.flush()
        self._add_version(clone, 1, definition, actor)
        self._audit(actor, "bulk.job_cloned", clone, {"from_job_id": str(source.id)})
        self.session.commit()
        return self.get_job(clone.id)

    def list_versions(self, job_id: UUID) -> list[JobVersionRead]:
        self._job(job_id)
        versions = self.session.scalars(
            select(BulkJobVersion)
            .where(
                BulkJobVersion.organization_id == self.organization_id,
                BulkJobVersion.job_id == job_id,
            )
            .order_by(BulkJobVersion.number.desc())
        )
        return [
            JobVersionRead(
                id=v.id,
                number=v.number,
                definition=JobDefinition.model_validate(v.definition),
                created_by_user_id=v.created_by_user_id,
                created_at=v.created_at,
            )
            for v in versions
        ]

    # --- preview -------------------------------------------------------------------------------

    def preview(self, definition: JobDefinition) -> PreviewResult:
        """Who the settings would reach now. Changes nothing."""
        self._check_references(definition)
        resolution = resolve(
            self.session,
            self.organization_id,
            definition,
            max_recipients=self.settings.bulk_max_recipients_per_run,
        )
        eligible = resolution.eligible
        excluded = [c for c in resolution.candidates if c.exclusion is not None]
        result = PreviewResult(
            total=len(resolution.candidates),
            eligible=len(eligible),
            excluded=resolution.exclusion_counts(),
            too_many=resolution.too_many,
            max_recipients=self.settings.bulk_max_recipients_per_run,
            template_problem=self._sendable_problem(definition),
            sample=[
                PreviewRecipient(
                    contact_id=c.contact_id,
                    display_name=c.display_name,
                    e164=c.e164,
                    body_parameters=list(c.body_parameters),
                )
                for c in eligible[:PREVIEW_SAMPLE_SIZE]
            ],
            excluded_sample=[
                PreviewExcluded(
                    contact_id=c.contact_id,
                    display_name=c.display_name,
                    e164=c.e164,
                    reason=c.exclusion.value if c.exclusion else "",
                )
                for c in excluded[:PREVIEW_SAMPLE_SIZE]
            ],
        )
        self.session.rollback()
        return result

    # --- runs ----------------------------------------------------------------------------------

    def create_run(
        self,
        job_id: UUID,
        body: RunCreate,
        *,
        actor: AuditActor,
        idempotency_key: str | None,
    ) -> tuple[RunRead, bool]:
        """Start a run of the job's latest version. Returns ``(run, created)``."""
        job = self._job(job_id, lock=True)
        if idempotency_key:
            existing = self.session.scalars(
                select(BulkRun).where(
                    BulkRun.organization_id == self.organization_id,
                    BulkRun.idempotency_key == idempotency_key,
                )
            ).one_or_none()
            if existing is not None:
                if existing.job_id != job.id:
                    raise IdempotencyKeyReusedError
                self.session.rollback()
                return self.get_run(existing.id), False
        if job.status is JobStatus.ARCHIVED:
            raise JobArchivedError
        if job.status is not JobStatus.ACTIVE:
            raise JobNotActiveError
        if body.expected_version != job.latest_version:
            raise JobRevisionConflictError(details={"current_version": job.latest_version})
        if self._active_run_id(job.id) is not None:
            raise RunAlreadyActiveError
        now = utcnow()
        scheduled_at = self._check_schedule(body.scheduled_at, now)

        version = self.session.scalars(
            select(BulkJobVersion).where(
                BulkJobVersion.organization_id == self.organization_id,
                BulkJobVersion.job_id == job.id,
                BulkJobVersion.number == job.latest_version,
            )
        ).one()
        definition = JobDefinition.model_validate(version.definition)
        self._require_sendable(definition, RunCannotStartError)
        spec = get_sendable_template(
            self.session,
            self.organization_id,
            phone_number_id=definition.phone_number_id,
            template_id=definition.template_id,
        )
        sender = sender_number_info(self.session, self.organization_id, definition.phone_number_id)
        assert sender is not None  # noqa: S101  # checked by _require_sendable
        snapshot = capture_template_snapshot(
            self.session, self.organization_id, definition.template_id
        )
        number = (
            self.session.scalar(
                select(func.max(BulkRun.number)).where(
                    BulkRun.organization_id == self.organization_id, BulkRun.job_id == job.id
                )
            )
            or 0
        ) + 1
        run = BulkRun(
            organization_id=self.organization_id,
            job_id=job.id,
            job_version_id=version.id,
            number=number,
            status=RunStatus.PREPARING,
            phone_number_id=sender.phone_number_id,
            display_phone_number=sender.display_phone_number,
            template_id=spec.template_id,
            template_snapshot_id=snapshot.id,
            template_name=spec.name,
            template_language=spec.language,
            quality_baseline=sender.quality_rating,
            scheduled_at=scheduled_at,
            exclusion_counts={},
            idempotency_key=idempotency_key,
            created_by_user_id=actor.user_id,
        )
        self.session.add(run)
        try:
            self.session.flush()
        except IntegrityError as exc:  # a run started at the same moment won the race
            self.session.rollback()
            raise RunAlreadyActiveError from exc
        record_run_event(
            self.session,
            run,
            "created",
            occurred_at=now,
            actor_user_id=actor.user_id,
            details={"version": job.latest_version, "scheduled_at": _iso(scheduled_at)},
        )
        add_event(
            self.session,
            event_type=RUN_CREATED,
            aggregate_type="bulk_run",
            aggregate_id=run.id,
            organization_id=self.organization_id,
            payload={"run_id": str(run.id)},
        )
        self._audit(
            actor,
            "bulk.run_created",
            job,
            {"run_id": str(run.id), "number": number, "version": job.latest_version},
        )
        self.session.commit()
        return self.get_run(run.id), True

    def list_runs(
        self, page: PageParams, *, job_id: UUID | None = None, status: RunStatus | None = None
    ) -> Page[RunSummary]:
        """Newest first. The cursor is the last run's id."""
        query = select(BulkRun).where(BulkRun.organization_id == self.organization_id)
        if job_id is not None:
            query = query.where(BulkRun.job_id == job_id)
        if status is not None:
            query = query.where(BulkRun.status == status)
        if page.after is not None:
            anchor = self.session.execute(
                select(BulkRun.created_at, BulkRun.id).where(
                    BulkRun.organization_id == self.organization_id, BulkRun.id == page.after
                )
            ).one_or_none()
            if anchor is not None:
                query = query.where(tuple_(BulkRun.created_at, BulkRun.id) < tuple_(*anchor))
        rows = list(
            self.session.scalars(
                query.order_by(BulkRun.created_at.desc(), BulkRun.id.desc()).limit(page.limit + 1)
            )
        )
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        return Page(
            items=self._run_summaries(rows),
            next_cursor=rows[-1].id if has_more and rows else None,
        )

    def get_run(self, run_id: UUID) -> RunRead:
        run = self._run(run_id)
        summary = self._run_summaries([run])[0]
        snapshot = template_snapshot(self.session, self.organization_id, run.template_snapshot_id)
        return RunRead(
            **summary.model_dump(),
            display_phone_number=run.display_phone_number,
            phone_number_id=run.phone_number_id,
            template_id=run.template_id,
            template_name=run.template_name,
            template_language=run.template_language,
            template_body=_body_text(snapshot.content) if snapshot else None,
            quality_baseline=run.quality_baseline,
            exclusion_counts=dict(run.exclusion_counts or {}),
            prepared_at=run.prepared_at,
            created_by_user_id=run.created_by_user_id,
            progress=self._progress(run.id),
        )

    def list_recipients(
        self,
        run_id: UUID,
        page: PageParams,
        *,
        state: RecipientState | None = None,
        delivery: Delivery | None = None,
    ) -> Page[RecipientRead]:
        """In send order. The cursor is the last recipient's id."""
        self._run(run_id)
        view = bulk_delivery_view(self.organization_id)
        query = (
            select(BulkRunRecipient, view.c.delivery, view.c.error_code)
            .outerjoin(view, view.c.message_id == BulkRunRecipient.message_id)
            .where(
                BulkRunRecipient.organization_id == self.organization_id,
                BulkRunRecipient.run_id == run_id,
            )
        )
        if state is not None:
            query = query.where(BulkRunRecipient.state == state)
        if delivery is not None:
            query = query.where(view.c.delivery == delivery.value)
        if page.after is not None:
            anchor = self.session.scalar(
                select(BulkRunRecipient.position).where(
                    BulkRunRecipient.organization_id == self.organization_id,
                    BulkRunRecipient.run_id == run_id,
                    BulkRunRecipient.id == page.after,
                )
            )
            if anchor is not None:
                query = query.where(BulkRunRecipient.position > anchor)
        rows = self.session.execute(
            query.order_by(BulkRunRecipient.position).limit(page.limit + 1)
        ).all()
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        names = contact_names(
            self.session,
            self.organization_id,
            {r.contact_id for r, _, _ in rows if r.contact_id is not None},
        )
        items = [
            RecipientRead(
                id=r.id,
                position=r.position,
                contact_id=r.contact_id,
                display_name=names.get(r.contact_id) if r.contact_id else None,
                e164=r.e164,
                state=r.state,
                reason=r.reason,
                message_id=r.message_id,
                delivery=Delivery(delivery_value) if delivery_value else None,
                error_code=error_code,
                submitted_at=r.submitted_at,
            )
            for r, delivery_value, error_code in rows
        ]
        return Page(items=items, next_cursor=rows[-1][0].id if has_more and rows else None)

    def list_run_events(self, run_id: UUID) -> list[RunEventRead]:
        self._run(run_id)
        events = self.session.scalars(
            select(BulkRunEvent)
            .where(
                BulkRunEvent.organization_id == self.organization_id, BulkRunEvent.run_id == run_id
            )
            .order_by(BulkRunEvent.occurred_at, BulkRunEvent.id)
        )
        return [
            RunEventRead(
                id=e.id,
                event_type=e.event_type,
                actor_user_id=e.actor_user_id,
                reason=e.reason,
                details=e.details,
                occurred_at=e.occurred_at,
            )
            for e in events
        ]

    def pause_run(self, run_id: UUID, *, actor: AuditActor) -> RunRead:
        run = self._run(run_id, lock=True)
        now = utcnow()
        if run.status is RunStatus.RUNNING:
            run.status = RunStatus.PAUSE_REQUESTED
            event = "pause_requested"
        elif run.status is RunStatus.QUEUED:
            run.status = RunStatus.PAUSED
            event = "paused"
        elif run.status in (RunStatus.PAUSED, RunStatus.PAUSE_REQUESTED):
            self.session.rollback()
            return self.get_run(run_id)
        else:
            raise RunStateConflictError(details={"status": run.status.value})
        run.status_reason = None
        record_run_event(self.session, run, event, occurred_at=now, actor_user_id=actor.user_id)
        self._audit_run(actor, "bulk.run_paused", run)
        self.session.commit()
        return self.get_run(run_id)

    def resume_run(self, run_id: UUID, *, actor: AuditActor) -> RunRead:
        run = self._run(run_id, lock=True)
        if run.status not in (RunStatus.PAUSED, RunStatus.PAUSE_REQUESTED):
            if run.status in (RunStatus.RUNNING, RunStatus.QUEUED):
                self.session.rollback()
                return self.get_run(run_id)
            raise RunStateConflictError(details={"status": run.status.value})
        sender = sender_number_info(self.session, self.organization_id, run.phone_number_id)
        if sender is None or not sender.active:
            raise RunCannotStartError(details={"reason": "sender_unavailable"})
        if quality_rank(sender.quality_rating) == _RED:
            raise RunCannotStartError(details={"reason": "sender_quality_low"})
        snapshot = template_snapshot(self.session, self.organization_id, run.template_snapshot_id)
        current_hash = template_content_hash(self.session, self.organization_id, run.template_id)
        if snapshot is None or current_hash != snapshot.content_hash:
            # The run promised to send the template as it was. Start a new run instead.
            raise RunCannotStartError(details={"reason": "template_changed"})
        run.status = RunStatus.QUEUED if run.started_at is None else RunStatus.RUNNING
        run.status_reason = None
        # The person saw the current quality and chose to go on: pause again only if it drops
        # further from here.
        run.quality_baseline = sender.quality_rating
        record_run_event(
            self.session,
            run,
            "resumed",
            occurred_at=utcnow(),
            actor_user_id=actor.user_id,
            details={"quality": sender.quality_rating},
        )
        self._audit_run(actor, "bulk.run_resumed", run)
        self.session.commit()
        return self.get_run(run_id)

    def cancel_run(self, run_id: UUID, *, actor: AuditActor) -> RunRead:
        run = self._run(run_id, lock=True)
        now = utcnow()
        if run.status in (RunStatus.PREPARING, RunStatus.RUNNING, RunStatus.PAUSE_REQUESTED):
            run.status = RunStatus.CANCEL_REQUESTED
            record_run_event(
                self.session, run, "cancel_requested", occurred_at=now, actor_user_id=actor.user_id
            )
        elif run.status in (RunStatus.QUEUED, RunStatus.PAUSED):
            not_sent = cancel_pending(self.session, run)
            run.status = RunStatus.CANCELLED
            run.finished_at = now
            record_run_event(
                self.session,
                run,
                "cancelled",
                occurred_at=now,
                actor_user_id=actor.user_id,
                details={"not_sent": not_sent},
            )
        elif run.status in (RunStatus.CANCELLED, RunStatus.CANCEL_REQUESTED):
            self.session.rollback()
            return self.get_run(run_id)
        else:
            raise RunStateConflictError(details={"status": run.status.value})
        self._audit_run(actor, "bulk.run_cancelled", run)
        self.session.commit()
        return self.get_run(run_id)

    # --- helpers -------------------------------------------------------------------------------

    def _job(self, job_id: UUID, *, lock: bool = False) -> BulkJob:
        query = select(BulkJob).where(
            BulkJob.organization_id == self.organization_id, BulkJob.id == job_id
        )
        if lock:
            query = query.with_for_update()
        job = self.session.scalars(query).one_or_none()
        if job is None:
            raise JobNotFoundError
        return job

    def _run(self, run_id: UUID, *, lock: bool = False) -> BulkRun:
        query = select(BulkRun).where(
            BulkRun.organization_id == self.organization_id, BulkRun.id == run_id
        )
        if lock:
            query = query.with_for_update()
        run = self.session.scalars(query).one_or_none()
        if run is None:
            raise RunNotFoundError
        return run

    def _check_editable(self, job: BulkJob, revision: int) -> None:
        if job.status is JobStatus.ARCHIVED:
            raise JobArchivedError
        if revision != job.revision:
            raise JobRevisionConflictError(details={"current_revision": job.revision})

    def _active_run_id(self, job_id: UUID) -> UUID | None:
        return self.session.scalar(
            select(BulkRun.id).where(
                BulkRun.organization_id == self.organization_id,
                BulkRun.job_id == job_id,
                BulkRun.status.in_(ACTIVE_RUN_STATUSES),
            )
        )

    def _latest_definition(self, job: BulkJob) -> JobDefinition:
        raw = self.session.scalar(
            select(BulkJobVersion.definition).where(
                BulkJobVersion.organization_id == self.organization_id,
                BulkJobVersion.job_id == job.id,
                BulkJobVersion.number == job.latest_version,
            )
        )
        return JobDefinition.model_validate(raw)

    def _add_version(
        self, job: BulkJob, number: int, definition: JobDefinition, actor: AuditActor
    ) -> None:
        self.session.add(
            BulkJobVersion(
                organization_id=self.organization_id,
                job_id=job.id,
                number=number,
                definition=definition.model_dump(mode="json"),
                phone_number_id=definition.phone_number_id,
                template_id=definition.template_id,
                created_by_user_id=actor.user_id,
                created_at=utcnow(),
            )
        )

    def _check_references(self, definition: JobDefinition) -> None:
        org = self.organization_id
        if not existing_phone_number_ids(self.session, org, {definition.phone_number_id}):
            raise JobInvalidError(details={"reason": "phone_number_not_found"})
        if not existing_template_ids(self.session, org, {definition.template_id}):
            raise JobInvalidError(details={"reason": "template_not_found"})
        tags = definition.tag_ids()
        if tags - existing_tag_ids(self.session, org, tags):
            raise JobInvalidError(details={"reason": "tag_not_found"})
        keys = definition.custom_field_keys()
        missing = keys - active_custom_field_keys(self.session, org, keys)
        if missing:
            raise JobInvalidError(
                details={"reason": "custom_field_not_found", "keys": sorted(missing)}
            )

    def _sendable_problem(self, definition: JobDefinition) -> str | None:
        """Why this sender and template cannot be used now, or None."""
        sender = sender_number_info(self.session, self.organization_id, definition.phone_number_id)
        if sender is None or not sender.active:
            return "sender_unavailable"
        if quality_rank(sender.quality_rating) == _RED:
            return "sender_quality_low"
        try:
            spec = get_sendable_template(
                self.session,
                self.organization_id,
                phone_number_id=definition.phone_number_id,
                template_id=definition.template_id,
            )
        except TemplateNotUsableError as exc:
            return exc.reason
        if len(spec.body_placeholders) != len(definition.variables):
            return "variable_count_mismatch"
        return None

    def _require_sendable(
        self, definition: JobDefinition, error: type[JobInvalidError] | type[RunCannotStartError]
    ) -> None:
        problem = self._sendable_problem(definition)
        if problem is not None:
            raise error(details={"reason": problem})

    @staticmethod
    def _check_schedule(scheduled_at: datetime | None, now: datetime) -> datetime | None:
        if scheduled_at is None:
            return None
        if scheduled_at.tzinfo is None:
            raise RunCannotStartError(details={"reason": "scheduled_at_needs_timezone"})
        if scheduled_at > now + MAX_SCHEDULE_AHEAD:
            raise RunCannotStartError(
                details={"reason": "scheduled_too_far_ahead", "max_days": MAX_SCHEDULE_AHEAD.days}
            )
        return scheduled_at if scheduled_at > now else None

    def _progress(self, run_id: UUID) -> RunProgress:
        progress = RunProgress()
        for state, count in self.session.execute(
            select(BulkRunRecipient.state, func.count())
            .where(
                BulkRunRecipient.organization_id == self.organization_id,
                BulkRunRecipient.run_id == run_id,
            )
            .group_by(BulkRunRecipient.state)
        ):
            setattr(progress, RecipientState(state).value, int(count))
        view = bulk_delivery_view(self.organization_id)
        progress.delivery = {
            str(delivery): int(count)
            for delivery, count in self.session.execute(
                select(view.c.delivery, func.count())
                .select_from(BulkRunRecipient)
                .join(view, view.c.message_id == BulkRunRecipient.message_id)
                .where(
                    BulkRunRecipient.organization_id == self.organization_id,
                    BulkRunRecipient.run_id == run_id,
                )
                .group_by(view.c.delivery)
            )
        }
        return progress

    def _run_summaries(self, runs: list[BulkRun]) -> list[RunSummary]:
        if not runs:
            return []
        job_names: dict[UUID, str] = {
            row.id: row.name
            for row in self.session.execute(
                select(BulkJob.id, BulkJob.name).where(
                    BulkJob.organization_id == self.organization_id,
                    BulkJob.id.in_({r.job_id for r in runs}),
                )
            )
        }
        version_numbers: dict[UUID, int] = {
            row.id: row.number
            for row in self.session.execute(
                select(BulkJobVersion.id, BulkJobVersion.number).where(
                    BulkJobVersion.organization_id == self.organization_id,
                    BulkJobVersion.id.in_({r.job_version_id for r in runs}),
                )
            )
        }
        return [
            RunSummary(
                id=r.id,
                job_id=r.job_id,
                job_name=job_names.get(r.job_id, ""),
                job_version=version_numbers.get(r.job_version_id, 0),
                number=r.number,
                status=r.status,
                status_reason=r.status_reason,
                total_recipients=r.total_recipients,
                eligible_recipients=r.eligible_recipients,
                scheduled_at=r.scheduled_at,
                started_at=r.started_at,
                finished_at=r.finished_at,
                created_at=r.created_at,
            )
            for r in runs
        ]

    def _job_reads(self, jobs: list[BulkJob]) -> list[JobRead]:
        if not jobs:
            return []
        ids = {j.id for j in jobs}
        definitions: dict[tuple[UUID, int], dict[str, Any]] = {
            (job_id, number): definition
            for job_id, number, definition in self.session.execute(
                select(
                    BulkJobVersion.job_id, BulkJobVersion.number, BulkJobVersion.definition
                ).where(
                    BulkJobVersion.organization_id == self.organization_id,
                    tuple_(BulkJobVersion.job_id, BulkJobVersion.number).in_(
                        [(j.id, j.latest_version) for j in jobs]
                    ),
                )
            )
        }
        latest_runs: dict[UUID, BulkRun] = {}
        for run in self.session.scalars(
            select(BulkRun)
            .where(BulkRun.organization_id == self.organization_id, BulkRun.job_id.in_(ids))
            .ext(distinct_on(BulkRun.job_id))
            .order_by(BulkRun.job_id, BulkRun.number.desc())
        ):
            latest_runs[run.job_id] = run
        summaries = {s.job_id: s for s in self._run_summaries(list(latest_runs.values()))}
        return [
            JobRead(
                id=j.id,
                name=j.name,
                description=j.description,
                status=j.status,
                revision=j.revision,
                latest_version=j.latest_version,
                definition=JobDefinition.model_validate(definitions[(j.id, j.latest_version)]),
                cloned_from_job_id=j.cloned_from_job_id,
                last_run=summaries.get(j.id),
                created_at=j.created_at,
                updated_at=j.updated_at,
                archived_at=j.archived_at,
            )
            for j in jobs
        ]

    def _audit(self, actor: AuditActor, action: str, job: BulkJob, summary: dict[str, Any]) -> None:
        record_audit(
            self.session,
            actor=actor,
            action=action,
            organization_id=self.organization_id,
            entity_type="bulk_job",
            entity_id=job.id,
            summary=summary,
        )

    def _audit_run(self, actor: AuditActor, action: str, run: BulkRun) -> None:
        record_audit(
            self.session,
            actor=actor,
            action=action,
            organization_id=self.organization_id,
            entity_type="bulk_run",
            entity_id=run.id,
            summary={"job_id": str(run.job_id), "status": run.status.value},
        )


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
