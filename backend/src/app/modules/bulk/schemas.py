"""API shapes for bulk jobs, the eligibility preview, runs and their recipients."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.bulk.definition import JobDefinition
from app.modules.bulk.models import JobStatus, RecipientState, RunStatus
from app.modules.messaging import Delivery

JobName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]

PREVIEW_SAMPLE_SIZE = 20


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- jobs ----------------------------------------------------------------------------------------


class JobCreate(_Input):
    name: JobName
    description: Description | None = None
    definition: JobDefinition


class JobUpdate(_Input):
    """Send only what changes, plus the ``revision`` you last read. A new ``definition``
    becomes a new version; runs that already started keep the version they started from."""

    revision: int = Field(ge=1)
    name: JobName | None = None
    description: Description | None = None
    definition: JobDefinition | None = None


class JobActivate(_Input):
    revision: int = Field(ge=1)


class JobClone(_Input):
    name: JobName | None = Field(default=None, description='Default: "Copy of <name>".')


class JobRead(BaseModel):
    id: UUID
    name: str
    description: str | None
    status: JobStatus
    revision: int
    latest_version: int
    definition: JobDefinition
    cloned_from_job_id: UUID | None
    last_run: RunSummary | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class JobVersionRead(BaseModel):
    id: UUID
    number: int
    definition: JobDefinition
    created_by_user_id: UUID | None
    created_at: datetime


# --- preview -------------------------------------------------------------------------------------


class PreviewRecipient(BaseModel):
    contact_id: UUID
    display_name: str | None
    e164: str | None
    body_parameters: list[str]


class PreviewExcluded(BaseModel):
    contact_id: UUID
    display_name: str | None
    e164: str | None
    reason: str


class PreviewRequest(_Input):
    definition: JobDefinition


class PreviewResult(BaseModel):
    """Who the job would send to right now. Nothing is saved; a run checks again."""

    total: int = Field(description="Contacts the audience picked.")
    eligible: int
    excluded: dict[str, int] = Field(description="Left out, by reason.")
    too_many: bool = Field(description="More contacts match than one run may hold.")
    max_recipients: int
    template_problem: str | None = Field(
        description="Why the template or sender cannot be used now (null when they can)."
    )
    sample: list[PreviewRecipient] = Field(description="The first few who would get it.")
    excluded_sample: list[PreviewExcluded]


# --- runs ----------------------------------------------------------------------------------------


class RunCreate(_Input):
    expected_version: int = Field(
        ge=1,
        description="The job version you previewed. If the job changed since, the run is "
        "refused so you can look again.",
    )
    scheduled_at: datetime | None = Field(
        default=None, description="Start at this time instead of straight away."
    )


class RunSummary(BaseModel):
    id: UUID
    job_id: UUID
    job_name: str
    job_version: int
    number: int
    status: RunStatus
    status_reason: str | None
    total_recipients: int
    eligible_recipients: int
    scheduled_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class RunProgress(BaseModel):
    pending: int = 0
    submitted: int = 0
    failed: int = 0
    cancelled: int = 0
    excluded: int = 0
    delivery: dict[str, int] = Field(
        default_factory=dict,
        description="Submitted messages by what happened to them (queued, sent, delivered, "
        "read, failed, ...).",
    )


class RunRead(RunSummary):
    display_phone_number: str
    phone_number_id: UUID
    template_id: UUID
    template_name: str
    template_language: str
    template_body: str | None = Field(description="The body text the run was started with.")
    quality_baseline: str | None
    exclusion_counts: dict[str, int]
    prepared_at: datetime | None
    created_by_user_id: UUID | None
    progress: RunProgress


class RecipientRead(BaseModel):
    id: UUID
    position: int
    contact_id: UUID | None
    display_name: str | None
    e164: str | None
    state: RecipientState
    reason: str | None
    message_id: UUID | None
    delivery: Delivery | None
    error_code: str | None
    submitted_at: datetime | None


class RunEventRead(BaseModel):
    id: UUID
    event_type: str
    actor_user_id: UUID | None
    reason: str | None
    details: dict[str, Any] | None
    occurred_at: datetime


JobRead.model_rebuild()
