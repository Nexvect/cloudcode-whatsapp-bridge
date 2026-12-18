"""Bulk messaging jobs and their runs (spec section 13).

    bulk_jobs               a saved campaign: name and status (draft, active, archived)
    bulk_job_versions       the campaign's settings, one immutable row per change
    bulk_runs               one send of one job version, with its frozen sender and template
    bulk_run_recipients     who a run sends to, frozen when the run is prepared
    bulk_run_events         what happened to a run, and who did it

Why versions and snapshots: a run points at the job version it started from, the template
snapshot it launched with and its own recipient rows. Editing the job afterwards writes a new
version, so it can never change a past or running run.

Why a recipient can never get two messages in one run: ``bulk_run_recipients`` is unique per
``(run_id, recipient_identity_key)``, and each recipient's message is queued with the
correlation key ``bulk:{recipient id}``, which the messages table keeps unique. A retried or
duplicated batch finds the existing message and queues nothing new.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class JobStatus(StrEnum):
    DRAFT = "draft"  # being written; cannot run
    ACTIVE = "active"  # can run
    ARCHIVED = "archived"  # "deleted": kept because runs point at it


class RunStatus(StrEnum):
    PREPARING = "preparing"  # recipients being frozen
    QUEUED = "queued"  # waiting for its time (or the next scheduler tick)
    RUNNING = "running"
    PAUSE_REQUESTED = "pause_requested"  # stops before the next batch
    PAUSED = "paused"
    CANCEL_REQUESTED = "cancel_requested"  # stops before the next batch
    CANCELLED = "cancelled"
    COMPLETED = "completed"  # every recipient handed over and out of our queue
    FAILED = "failed"  # could not be prepared (see ``status_reason``)


# A job has at most one run in these states at a time.
ACTIVE_RUN_STATUSES = (
    RunStatus.PREPARING,
    RunStatus.QUEUED,
    RunStatus.RUNNING,
    RunStatus.PAUSE_REQUESTED,
    RunStatus.PAUSED,
    RunStatus.CANCEL_REQUESTED,
)
FINAL_RUN_STATUSES = (RunStatus.CANCELLED, RunStatus.COMPLETED, RunStatus.FAILED)


class RecipientState(StrEnum):
    PENDING = "pending"  # not handed to the messaging service yet
    EXCLUDED = "excluded"  # never sent: ``reason`` says why (opted out, suppressed, ...)
    SUBMITTED = "submitted"  # a message was queued; its delivery is the message's state
    FAILED = "failed"  # the messaging service refused it: ``reason`` says why
    CANCELLED = "cancelled"  # the run was cancelled before this recipient's turn


class BulkJob(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "bulk_jobs"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint("latest_version >= 1", name="latest_version_positive"),
        Index("ix_bulk_jobs_org_status", "organization_id", "status"),
    )

    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[JobStatus] = mapped_column(
        str_enum_column_type(JobStatus, "bulk_job_status"), default=JobStatus.DRAFT
    )
    # The number of the newest row in bulk_job_versions.
    latest_version: Mapped[int] = mapped_column(default=1, server_default="1")
    # Bumped on every change (name, status, settings): refuses an edit based on an old copy.
    revision: Mapped[int] = mapped_column(default=1, server_default="1")
    cloned_from_job_id: Mapped[UUID | None]
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    archived_at: Mapped[datetime | None]


class BulkJobVersion(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Never updated or deleted once written."""

    __tablename__ = "bulk_job_versions"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("job_id", "number"),
        ForeignKeyConstraint(
            ["job_id", "organization_id"],
            ["bulk_jobs.id", "bulk_jobs.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["phone_number_id", "organization_id"],
            ["meta_phone_numbers.id", "meta_phone_numbers.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["template_id", "organization_id"],
            ["meta_templates.id", "meta_templates.organization_id"],
            ondelete="RESTRICT",
        ),
    )

    job_id: Mapped[UUID] = mapped_column(index=True)
    number: Mapped[int]
    # Checked by definition.JobDefinition on every write; the two IDs below are copied out of
    # it so the database can check they belong to this organization.
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    phone_number_id: Mapped[UUID]
    template_id: Mapped[UUID]
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime]


class BulkRun(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "bulk_runs"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("job_id", "number"),
        ForeignKeyConstraint(
            ["job_id", "organization_id"],
            ["bulk_jobs.id", "bulk_jobs.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["job_version_id", "organization_id"],
            ["bulk_job_versions.id", "bulk_job_versions.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["phone_number_id", "organization_id"],
            ["meta_phone_numbers.id", "meta_phone_numbers.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["template_id", "organization_id"],
            ["meta_templates.id", "meta_templates.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["template_snapshot_id", "organization_id"],
            ["meta_template_snapshots.id", "meta_template_snapshots.organization_id"],
            ondelete="RESTRICT",
        ),
        # One unfinished run per job: a double click cannot start the same campaign twice.
        Index(
            "uq_bulk_runs_one_active_per_job",
            "job_id",
            unique=True,
            postgresql_where=text(
                "status IN ('preparing', 'queued', 'running', 'pause_requested', 'paused', "
                "'cancel_requested')"
            ),
        ),
        Index(
            "uq_bulk_runs_org_idempotency_key",
            "organization_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        # The scheduler's query: runs that need a step.
        Index(
            "ix_bulk_runs_due",
            "status",
            "scheduled_at",
            postgresql_where=text(
                "status IN ('preparing', 'queued', 'running', 'pause_requested', "
                "'cancel_requested')"
            ),
        ),
        Index("ix_bulk_runs_org_created", "organization_id", "created_at"),
    )

    job_id: Mapped[UUID] = mapped_column(index=True)
    job_version_id: Mapped[UUID]
    number: Mapped[int]  # 1, 2, 3 ... per job
    status: Mapped[RunStatus] = mapped_column(
        str_enum_column_type(RunStatus, "bulk_run_status"), default=RunStatus.PREPARING
    )
    # Why it is paused, failed or held (a machine-readable code).
    status_reason: Mapped[str | None] = mapped_column(String(64))
    # Frozen at creation: the sender and the template exactly as they were.
    phone_number_id: Mapped[UUID]
    display_phone_number: Mapped[str] = mapped_column(String(32))
    template_id: Mapped[UUID]
    template_snapshot_id: Mapped[UUID]
    template_name: Mapped[str] = mapped_column(String(512))
    template_language: Mapped[str] = mapped_column(String(16))
    # The sender's quality when the run started (or was last resumed). A drop below it pauses
    # the run (spec 10.7).
    quality_baseline: Mapped[str | None] = mapped_column(String(16))
    scheduled_at: Mapped[datetime | None]
    prepared_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    total_recipients: Mapped[int] = mapped_column(default=0, server_default="0")
    eligible_recipients: Mapped[int] = mapped_column(default=0, server_default="0")
    # {"opted_out": 3, "suppressed": 1, ...}: written once, when the run is prepared.
    exclusion_counts: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class BulkRunRecipient(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "bulk_run_recipients"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        # THE guard: one row, so at most one message, per WhatsApp number per run.
        UniqueConstraint("run_id", "recipient_identity_key"),
        UniqueConstraint("run_id", "position"),
        ForeignKeyConstraint(
            ["run_id", "organization_id"],
            ["bulk_runs.id", "bulk_runs.organization_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["message_id", "organization_id"],
            ["messages.id", "messages.organization_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "state = 'excluded' OR recipient_identity_key IS NOT NULL",
            name="sendable_has_identity_key",
        ),
        CheckConstraint(
            "(state = 'submitted') = (message_id IS NOT NULL)", name="submitted_has_message"
        ),
        Index("ix_bulk_run_recipients_run_state", "run_id", "state", "position"),
        Index("ix_bulk_run_recipients_message", "message_id"),
    )

    run_id: Mapped[UUID]
    position: Mapped[int]  # send order within the run
    # The WhatsApp ID (international digits). Null only for excluded rows with no number.
    recipient_identity_key: Mapped[str | None] = mapped_column(String(32))
    contact_id: Mapped[UUID | None] = mapped_column(index=True)
    e164: Mapped[str | None] = mapped_column(String(16))
    # The template's body values for this recipient, worked out when the run was prepared.
    body_parameters: Mapped[list[str]] = mapped_column(JSONB, default=list)
    state: Mapped[RecipientState] = mapped_column(
        str_enum_column_type(RecipientState, "bulk_recipient_state"),
        default=RecipientState.PENDING,
    )
    reason: Mapped[str | None] = mapped_column(String(64))
    message_id: Mapped[UUID | None]
    submitted_at: Mapped[datetime | None]


class BulkRunEvent(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Append-only: created, prepared, started, paused (by whom or why), resumed, ..."""

    __tablename__ = "bulk_run_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "organization_id"],
            ["bulk_runs.id", "bulk_runs.organization_id"],
            ondelete="CASCADE",
        ),
        Index("ix_bulk_run_events_run_occurred", "run_id", "occurred_at"),
    )

    run_id: Mapped[UUID]
    event_type: Mapped[str] = mapped_column(String(48))
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str | None] = mapped_column(String(64))
    # IDs and counts only, never message text.
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    occurred_at: Mapped[datetime]
