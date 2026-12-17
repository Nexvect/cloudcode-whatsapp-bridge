"""Audit trail (spec section 23.4): who did what, to which record, when, and from where.

Append-only: a database trigger (see the migration) rejects UPDATE and DELETE, so not even a
bug in the application can rewrite history.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base, UUIDPrimaryKeyMixin, str_enum_column_type


class AuditActorType(StrEnum):
    USER = "user"  # a member acting inside their organization
    PLATFORM_USER = "platform_user"  # CloudCode staff acting with a platform role
    SYSTEM = "system"  # background job, Meta sync, ...
    ANONYMOUS = "anonymous"  # e.g. a failed login for an unknown email


class AuditEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_org_occurred", "organization_id", "occurred_at"),)

    # NULL = platform-level event (e.g. a login), visible only with platform access.
    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT")
    )
    occurred_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    actor_type: Mapped[AuditActorType] = mapped_column(
        str_enum_column_type(AuditActorType, "audit_actor_type")
    )
    # No foreign key on purpose: the audit trail must outlive whatever it refers to.
    actor_user_id: Mapped[UUID | None] = mapped_column(index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    # Small before/after summary of what changed. NEVER passwords, tokens or message bodies.
    summary: Mapped[dict[str, object]] = mapped_column(default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    request_id: Mapped[str | None] = mapped_column(String(128))
