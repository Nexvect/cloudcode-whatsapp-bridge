"""API shapes for the platform console."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.infrastructure.outbox import OutboxStatus
from app.modules.organizations import OrganizationStatus
from app.modules.webhooks import WebhookProcessingState


class _FromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class OutboxSummaryRead(_FromAttributes):
    pending: int
    dead: int
    oldest_pending_seconds: float | None


class WebhookSummaryRead(_FromAttributes):
    waiting: int
    oldest_waiting_seconds: float | None
    by_state_last_day: dict[str, int]


class OverviewRead(BaseModel):
    platform_sending_paused: bool
    paused_organizations: int
    outbox: OutboxSummaryRead
    webhooks: WebhookSummaryRead
    bulk_runs_active: dict[str, int]
    outbound_last_15_minutes: dict[str, int]


class OrganizationHealthRead(BaseModel):
    id: UUID
    name: str
    slug: str
    status: OrganizationStatus
    sending_paused: bool
    connections_by_state: dict[str, int]
    numbers: int
    numbers_paused: int
    numbers_low_quality: int


class PhoneNumberHealthRead(_FromAttributes):
    id: UUID
    organization_id: UUID
    display_phone_number: str
    quality_rating: str | None
    sending_paused: bool


class NumberPauseSet(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class OrganizationStatusSet(BaseModel):
    status: OrganizationStatus
    reason: str = Field(min_length=3, max_length=500)


class OutboxEventRead(_FromAttributes):
    """Metadata only: payloads can hold encrypted tokens and are never listed."""

    id: UUID
    event_type: str
    aggregate_type: str
    aggregate_id: UUID
    organization_id: UUID | None
    status: OutboxStatus
    attempts: int
    last_error: str | None
    created_at: datetime
    published_at: datetime | None
    request_id: str | None


class WebhookEventRead(_FromAttributes):
    """Metadata only: the payload holds customer messages and is never listed."""

    id: UUID
    organization_id: UUID | None
    field: str
    meta_waba_id: str | None
    meta_phone_number_id: str | None
    processing_state: WebhookProcessingState
    error_code: str | None
    attempts: int
    received_at: datetime
    processed_at: datetime | None


class SupportGrantCreate(BaseModel):
    organization_id: UUID
    reason: str = Field(min_length=10, max_length=500, description="Why you need to look")
    minutes: int | None = Field(default=None, ge=5, description="Default 60; capped by settings")


class SupportGrantRead(_FromAttributes):
    id: UUID
    organization_id: UUID
    user_id: UUID
    reason: str
    created_at: datetime
    expires_at: datetime
    ended_at: datetime | None
    ended_by_user_id: UUID | None
    active: bool = False
