"""Conversations, messages and their delivery history (spec sections 10, 11 and 22.4).

Two separate states on every outbound message (spec 10.5):

    processing_state   what OUR system did:  QUEUED → SENDING → ACCEPTED_BY_META
                                              (or RETRY_WAIT, UNKNOWN_OUTCOME, REJECTED, ABANDONED)
    provider_status    what META reports:    SENT → DELIVERED → READ   (or FAILED)

"Meta accepted it" is not "the customer got it". Keeping both stops a worker's success from
being shown as a delivery.

The customer service window (spec 10.8) is stored on the conversation: a conversation is
exactly one (sender number, customer identity) pair, which is the window's scope.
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class ConversationStatus(StrEnum):
    OPEN = "open"
    PENDING = "pending"
    RESOLVED = "resolved"


class AutomationState(StrEnum):
    ACTIVE = "active"
    PAUSED_FOR_MANUAL = "paused_for_manual"


class ConversationEventType(StrEnum):
    """Every change to a conversation's handling (Phase 6). Messages are not events."""

    CREATED = "created"
    REOPENED = "reopened"
    STATUS_CHANGED = "status_changed"
    TEAM_CHANGED = "team_changed"
    ASSIGNED = "assigned"
    UNASSIGNED = "unassigned"
    AUTOMATION_PAUSED = "automation_paused"
    AUTOMATION_RESUMED = "automation_resumed"


class ConversationActorType(StrEnum):
    USER = "user"
    SYSTEM = "system"  # routing, a customer's reply reopening a conversation


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageSource(StrEnum):
    CUSTOMER = "customer"
    INBOX_AGENT = "inbox_agent"
    AUTOMATION = "automation"
    BULK_JOB = "bulk_job"
    FUTURE_CONNECTOR = "future_connector"
    WHATSAPP_BUSINESS_APP = "whatsapp_business_app"  # Coexistence echo: sent from the phone app
    HISTORY_SYNC = "history_sync"  # Coexistence: old messages imported at onboarding


class ProcessingState(StrEnum):
    QUEUED = "queued"
    SENDING = "sending"
    ACCEPTED_BY_META = "accepted_by_meta"
    RETRY_WAIT = "retry_wait"
    UNKNOWN_OUTCOME = "unknown_outcome"  # may or may not have been sent: never auto-resend
    REJECTED = "rejected"
    ABANDONED = "abandoned"


class ProviderStatus(StrEnum):
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        # Channel context (spec 11.3): one conversation per sender number + customer identity.
        UniqueConstraint("organization_id", "phone_number_id", "identity_id"),
        ForeignKeyConstraint(
            ["phone_number_id", "organization_id"],
            ["meta_phone_numbers.id", "meta_phone_numbers.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["identity_id", "organization_id"],
            ["contact_channel_identities.id", "contact_channel_identities.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["contact_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="RESTRICT",
        ),
        # Phase 6: the team whose queue holds the conversation, and the person handling it.
        # Teams are archived, never deleted; memberships are deactivated, never deleted.
        ForeignKeyConstraint(
            ["team_id", "organization_id"],
            ["teams.id", "teams.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "assignee_user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            ondelete="RESTRICT",
        ),
        Index("ix_conversations_org_last_message", "organization_id", "last_message_at"),
        Index("ix_conversations_org_status", "organization_id", "status"),
        Index("ix_conversations_org_team_status", "organization_id", "team_id", "status"),
        Index(
            "ix_conversations_org_assignee_status", "organization_id", "assignee_user_id", "status"
        ),
        Index("ix_conversations_org_created", "organization_id", "created_at"),  # reports
    )

    phone_number_id: Mapped[UUID] = mapped_column(index=True)
    identity_id: Mapped[UUID] = mapped_column(index=True)
    contact_id: Mapped[UUID] = mapped_column(index=True)
    status: Mapped[ConversationStatus] = mapped_column(
        str_enum_column_type(ConversationStatus, "conversation_status"),
        default=ConversationStatus.OPEN,
    )
    automation_state: Mapped[AutomationState] = mapped_column(
        str_enum_column_type(AutomationState, "conversation_automation_state"),
        default=AutomationState.ACTIVE,
    )
    last_inbound_at: Mapped[datetime | None]
    last_outbound_at: Mapped[datetime | None]
    last_message_at: Mapped[datetime | None]
    last_message_preview: Mapped[str | None] = mapped_column(String(200))
    unread_count: Mapped[int] = mapped_column(default=0, server_default="0")
    # Free-form messages are allowed until this time (last customer message + 24 h).
    window_expires_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    team_id: Mapped[UUID | None]
    assignee_user_id: Mapped[UUID | None]
    assigned_at: Mapped[datetime | None]
    # Manual takeover (spec 11): set when a person took over from automation.
    automation_paused_at: Mapped[datetime | None]
    automation_paused_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class ConversationEvent(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Append-only history of a conversation's handling: who changed what, when and why."""

    __tablename__ = "conversation_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "organization_id"],
            ["conversations.id", "conversations.organization_id"],
            ondelete="RESTRICT",
        ),
        Index("ix_conversation_events_conversation", "conversation_id", "id"),
        # Used by reports to count reopens and resolutions in a period.
        Index(
            "ix_conversation_events_org_type_created", "organization_id", "event_type", "created_at"
        ),
    )

    conversation_id: Mapped[UUID]
    event_type: Mapped[ConversationEventType] = mapped_column(
        str_enum_column_type(ConversationEventType, "conversation_event_type")
    )
    actor_type: Mapped[ConversationActorType] = mapped_column(
        str_enum_column_type(ConversationActorType, "conversation_actor_type")
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Plain values (a status, a team ID, a user ID), never message content.
    from_value: Mapped[str | None] = mapped_column(String(64))
    to_value: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ConversationNote(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """An internal note on a conversation. Staff only: never sent to the customer."""

    __tablename__ = "conversation_notes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "organization_id"],
            ["conversations.id", "conversations.organization_id"],
            ondelete="RESTRICT",
        ),
        Index("ix_conversation_notes_conversation", "conversation_id", "id"),
    )

    conversation_id: Mapped[UUID]
    author_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Message(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        ForeignKeyConstraint(
            ["conversation_id", "organization_id"],
            ["conversations.id", "conversations.organization_id"],
            ondelete="RESTRICT",
        ),
        # Meta's message ID is unique: a repeated webhook can never create a second row.
        Index(
            "uq_messages_wamid", "wamid", unique=True, postgresql_where=text("wamid IS NOT NULL")
        ),
        # The sender's own idempotency key (agent request, automation run, bulk recipient).
        Index(
            "uq_messages_org_correlation_key",
            "organization_id",
            "correlation_key",
            unique=True,
            postgresql_where=text("correlation_key IS NOT NULL"),
        ),
        Index("ix_messages_conversation_occurred", "conversation_id", "occurred_at"),
        Index("ix_messages_org_occurred", "organization_id", "occurred_at"),  # reports
        # platform metrics: "outbound outcomes in the last 15 minutes" (tiny, append-friendly)
        Index("ix_messages_created_brin", "created_at", postgresql_using="brin"),
        # The sweeper's query: due outbound work.
        Index(
            "ix_messages_due",
            "next_attempt_at",
            postgresql_where=text("processing_state IN ('queued', 'retry_wait')"),
        ),
        Index(
            "ix_messages_sending",
            "sending_started_at",
            postgresql_where=text("processing_state = 'sending'"),
        ),
        CheckConstraint(
            "(direction = 'inbound') = (processing_state IS NULL)",
            name="processing_state_outbound_only",
        ),
    )

    conversation_id: Mapped[UUID] = mapped_column(index=True)
    phone_number_id: Mapped[UUID]
    direction: Mapped[MessageDirection] = mapped_column(
        str_enum_column_type(MessageDirection, "message_direction")
    )
    source: Mapped[MessageSource] = mapped_column(
        str_enum_column_type(MessageSource, "message_source")
    )
    message_type: Mapped[str] = mapped_column(String(32))  # text, template, image, ...
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    wamid: Mapped[str | None] = mapped_column(String(255))
    reply_to_wamid: Mapped[str | None] = mapped_column(String(255))
    correlation_key: Mapped[str | None] = mapped_column(String(200))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # When it happened for the customer: Meta's timestamp for inbound, creation for outbound.
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())

    processing_state: Mapped[ProcessingState | None] = mapped_column(
        str_enum_column_type(ProcessingState, "message_processing_state")
    )
    provider_status: Mapped[ProviderStatus | None] = mapped_column(
        str_enum_column_type(ProviderStatus, "message_provider_status")
    )
    attempt_count: Mapped[int] = mapped_column(default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None]
    sending_started_at: Mapped[datetime | None]
    accepted_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    read_at: Mapped[datetime | None]
    failed_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    last_error_detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class MessageStatusEvent(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Append-only history of provider statuses (spec 10.9). Never updated."""

    __tablename__ = "message_status_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["message_id", "organization_id"],
            ["messages.id", "messages.organization_id"],
            ondelete="RESTRICT",
        ),
    )

    message_id: Mapped[UUID] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(16))
    provider_timestamp: Mapped[datetime]
    # wamid + status + timestamp: the same webhook delivered twice is stored once.
    dedup_key: Mapped[str] = mapped_column(String(320), unique=True)
    errors: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    webhook_event_id: Mapped[UUID | None]
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PauseScope(StrEnum):
    PLATFORM = "platform"
    ORGANIZATION = "organization"


class OutboundPause(UUIDPrimaryKeyMixin, Base):
    """Kill switches above the number level (spec 24.4). Number pauses live on the number.

    A platform table (no tenant RLS): only platform staff manage it, and the sender reads it
    before every Meta call. The row's existence IS the pause; deleting it resumes sending.
    """

    __tablename__ = "outbound_pauses"
    __table_args__ = (
        CheckConstraint(
            "(scope = 'platform') = (organization_id IS NULL)", name="scope_matches_target"
        ),
        Index(
            "uq_outbound_pauses_platform",
            "scope",
            unique=True,
            postgresql_where=text("scope = 'platform'"),
        ),
        Index(
            "uq_outbound_pauses_organization",
            "organization_id",
            unique=True,
            postgresql_where=text("organization_id IS NOT NULL"),
        ),
    )

    scope: Mapped[PauseScope] = mapped_column(str_enum_column_type(PauseScope, "pause_scope"))
    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    reason: Mapped[str] = mapped_column(Text)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MediaKind(StrEnum):
    """The WhatsApp message types that carry a file."""

    IMAGE = "image"
    AUDIO = "audio"  # includes voice notes
    VIDEO = "video"
    DOCUMENT = "document"
    STICKER = "sticker"  # received only


class MediaState(StrEnum):
    """Lifecycle of a stored file (Phase 4b).

    UPLOADED     an agent's upload is recorded; the bytes are being written to storage
    PROCESSING   inbound: we know Meta has a file and a worker is fetching our own copy
    AVAILABLE    our copy is in storage and may be downloaded through a short-lived link
    FAILED       we could not get or accept the file (see ``error_code``); nothing is served
    DELETED      the stored copy was removed; the row stays as history
    """

    UPLOADED = "uploaded"
    PROCESSING = "processing"
    AVAILABLE = "available"
    FAILED = "failed"
    DELETED = "deleted"


class MessageMedia(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    """One file attached (or about to be attached) to one message.

    The bytes live in object storage under ``org/<organization_id>/media/<id>``, never in the
    database. ``storage_key`` is internal: the API never returns it, only short-lived links.
    """

    __tablename__ = "message_media"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        ForeignKeyConstraint(
            ["message_id", "organization_id"],
            ["messages.id", "messages.organization_id"],
            ondelete="RESTRICT",
        ),
        # A message carries at most one file.
        Index(
            "uq_message_media_message",
            "message_id",
            unique=True,
            postgresql_where=text("message_id IS NOT NULL"),
        ),
        # The sweeper's queries.
        Index(
            "ix_message_media_unsettled",
            "state",
            "updated_at",
            postgresql_where=text("state IN ('uploaded', 'processing')"),
        ),
        CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="size_not_negative"),
        CheckConstraint(
            "(state = 'available') = (available_at IS NOT NULL AND deleted_at IS NULL)",
            name="available_has_timestamp",
        ),
    )

    # Null for an agent's upload until a message uses it.
    message_id: Mapped[UUID | None]
    direction: Mapped[MessageDirection] = mapped_column(
        str_enum_column_type(MessageDirection, "message_direction")
    )
    kind: Mapped[MediaKind] = mapped_column(str_enum_column_type(MediaKind, "media_kind"))
    state: Mapped[MediaState] = mapped_column(str_enum_column_type(MediaState, "media_state"))
    meta_media_id: Mapped[str | None] = mapped_column(String(255))
    meta_uploaded_at: Mapped[datetime | None]  # outbound: when Meta took our copy
    mime_type: Mapped[str | None] = mapped_column(String(127))
    filename: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int | None]
    sha256: Mapped[str | None] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(255))
    error_code: Mapped[str | None] = mapped_column(String(64))
    attempt_count: Mapped[int] = mapped_column(default=0, server_default="0")
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    available_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None]
