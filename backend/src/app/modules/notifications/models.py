"""In-app notifications and each person's choices about them (spec section 18).

    notifications              one message for one person in one organization
    notification_preferences   per person and kind: show in the app? send an email?

A notification is written for each recipient, so marking it read is a one-row update and the
unread count is one indexed count. Rows hold titles and links, never message content.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base, TenantMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class NotificationKind(StrEnum):
    CONVERSATION_ASSIGNED = "conversation.assigned"
    AUTOMATION_NOTIFY = "automation.notify"  # an automation rule's "notify" action
    BULK_RUN_AUTO_PAUSED = "bulk.run_auto_paused"
    CONNECTION_NEEDS_ATTENTION = "connection.needs_attention"


# What a person gets until they change it: everything in the app, and email only for the
# problems that stop sending.
DEFAULT_EMAIL_KINDS = frozenset(
    {NotificationKind.BULK_RUN_AUTO_PAUSED, NotificationKind.CONNECTION_NEEDS_ATTENTION}
)


class Notification(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        # "my notifications, newest first" and "my unread count"
        Index("ix_notifications_user_recent", "organization_id", "user_id", "id"),
        Index(
            "ix_notifications_user_unread",
            "organization_id",
            "user_id",
            postgresql_where=text("read_at IS NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    kind: Mapped[NotificationKind] = mapped_column(
        str_enum_column_type(NotificationKind, "notification_kind")
    )
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(300))  # path inside the dashboard
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    read_at: Mapped[datetime | None]


class NotificationPreference(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """A row exists only once someone changes a default."""

    __tablename__ = "notification_preferences"
    __table_args__ = (UniqueConstraint("organization_id", "user_id", "kind"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    kind: Mapped[NotificationKind] = mapped_column(
        str_enum_column_type(NotificationKind, "notification_preference_kind")
    )
    in_app: Mapped[bool] = mapped_column(default=True, server_default="true")
    email: Mapped[bool] = mapped_column(default=False, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=func.now()
    )
