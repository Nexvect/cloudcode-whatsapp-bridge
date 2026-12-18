"""API shapes for notifications."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.notifications.models import NotificationKind


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: NotificationKind
    title: str
    body: str | None
    link: str | None = Field(description="A path inside the dashboard, e.g. /inbox/?id=…")
    entity_type: str | None
    entity_id: UUID | None
    created_at: datetime
    read_at: datetime | None


class UnreadCountRead(BaseModel):
    unread: int


class MarkedReadRead(BaseModel):
    marked: int


class NotificationPreferenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: NotificationKind
    in_app: bool
    email: bool


class NotificationPreferencesUpdate(BaseModel):
    preferences: list[NotificationPreferenceRead] = Field(min_length=1, max_length=20)
