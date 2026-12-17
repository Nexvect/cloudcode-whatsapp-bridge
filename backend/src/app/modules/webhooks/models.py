"""Raw Meta webhook events, one row per ``entry[].changes[]`` item (spec section 9).

A platform table, without RLS: the receiver stores the event BEFORE it knows which tenant it
belongs to. The worker resolves the tenant from OUR registry (never from the payload) and
fills ``organization_id`` once it knows it.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin, str_enum_column_type


class WebhookProcessingState(StrEnum):
    RECEIVED = "received"  # stored, waiting for the worker
    PROCESSED = "processed"
    UNMAPPED = "unmapped"  # names a number/WABA we do not know (or no longer own)
    UNSUPPORTED = "unsupported"  # a field we do not handle yet; kept for review
    FAILED = "failed"  # gave up after retries; error_code says why


class WebhookEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "webhook_events"
    __table_args__ = (
        Index(
            "ix_webhook_events_pending",
            "received_at",
            postgresql_where=text("processing_state = 'received'"),
        ),
    )

    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), index=True
    )
    field: Mapped[str] = mapped_column(String(64))
    meta_waba_id: Mapped[str | None] = mapped_column(String(64))
    meta_phone_number_id: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # sha256(entry id + field + canonical JSON of value): Meta re-delivers, we store once.
    dedup_key: Mapped[str] = mapped_column(String(64), unique=True)
    processing_state: Mapped[WebhookProcessingState] = mapped_column(
        str_enum_column_type(WebhookProcessingState, "webhook_processing_state"),
        default=WebhookProcessingState.RECEIVED,
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processed_at: Mapped[datetime | None]
