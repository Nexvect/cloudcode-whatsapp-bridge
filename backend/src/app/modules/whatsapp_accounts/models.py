"""Meta asset registry (spec section 8.1): one table per kind of Meta asset.

    Organization (tenant)
      └─ MetaConnection ............. one Embedded Signup grant: encrypted token + state
           ├─ MetaOnboardingSession . one attempt to connect (nonce, raw session event)
           └─ MetaMessagingAccount .. a WABA: templates, billing, webhook subscription
                ├─ MetaPhoneNumber .. a sender (phone_number_id)
                ├─ MetaTemplate ..... approved message templates (+ snapshots)
                └─ MetaAccountLink .. ↔ MetaWhatsAppAccount (WAAC), when Meta reports one
      MetaBusinessPortfolio ......... the customer's Meta Business Portfolio

Nothing is one-to-one: an organization may connect several portfolios, WABAs and numbers.
Meta IDs are strings. Every child row repeats ``organization_id`` and points at its parent with
a COMPOSITE foreign key ``(parent_id, organization_id)``, so the database itself refuses a row
that links two tenants' data together.

A WABA or number can be connected to only one organization at a time: the partial unique
indexes ignore disconnected rows, so a customer can reconnect (or move) an account later.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKeyConstraint, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class ConnectionState(StrEnum):
    """Spec section 7.6. Allowed moves are in ``state_machine.py``."""

    CREATED = "created"
    IN_PROGRESS = "in_progress"
    CODE_RECEIVED = "code_received"
    TOKEN_EXCHANGED = "token_exchanged"  # noqa: S105  # a state name, not a secret
    ASSETS_DISCOVERED = "assets_discovered"
    WEBHOOK_SUBSCRIBED = "webhook_subscribed"
    SYNCING = "syncing"
    VALIDATING = "validating"
    ACTIVE = "active"
    ACTION_REQUIRED = "action_required"
    FAILED = "failed"
    DISCONNECTED = "disconnected"


class ConnectionMode(StrEnum):
    UNKNOWN = "unknown"  # not known until Embedded Signup finishes
    STANDARD = "standard"  # Cloud API only
    COEXISTENCE = "coexistence"  # WhatsApp Business App + Cloud API on the same number


class AssetStatus(StrEnum):
    ACTIVE = "active"
    DISCONNECTED = "disconnected"


class SyncState(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    REQUESTED = "requested"
    COMPLETED = "completed"
    EXPIRED = "expired"


class MetaConnection(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "meta_connections"
    __table_args__ = (UniqueConstraint("id", "organization_id"),)

    state: Mapped[ConnectionState] = mapped_column(
        str_enum_column_type(ConnectionState, "meta_connection_state"),
        default=ConnectionState.CREATED,
    )
    mode: Mapped[ConnectionMode] = mapped_column(
        str_enum_column_type(ConnectionMode, "meta_connection_mode"),
        default=ConnectionMode.UNKNOWN,
    )
    created_by_user_id: Mapped[UUID | None]
    business_portfolio_id: Mapped[UUID | None]

    # Token vault (spec section 8.3). Only ciphertext is stored; see credentials.py.
    token_ciphertext: Mapped[str | None] = mapped_column(Text)
    token_type: Mapped[str | None] = mapped_column(String(50))
    granted_scopes: Mapped[list[str]] = mapped_column(JSONB, default=list)
    token_issued_at: Mapped[datetime | None]
    token_expires_at: Mapped[datetime | None]
    token_last_validated_at: Mapped[datetime | None]

    # What the customer sees, and what support sees.
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    last_error_message: Mapped[str | None] = mapped_column(String(500))
    last_error_diagnostic: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    state_changed_at: Mapped[datetime | None]
    activated_at: Mapped[datetime | None]
    disconnected_at: Mapped[datetime | None]


class MetaOnboardingSession(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    """One Embedded Signup attempt. ``state_nonce_hash`` ties the popup's result to THIS
    attempt by THIS organization (it is the OAuth ``state`` check)."""

    __tablename__ = "meta_onboarding_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["connection_id", "organization_id"],
            ["meta_connections.id", "meta_connections.organization_id"],
            ondelete="RESTRICT",
        ),
    )

    connection_id: Mapped[UUID] = mapped_column(index=True)
    initiated_by_user_id: Mapped[UUID | None]
    state_nonce_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    completed_at: Mapped[datetime | None]
    code_ciphertext: Mapped[str | None] = mapped_column(Text)  # cleared after the exchange
    # The parsed v5 session info and the event name, for support. No secrets in it.
    session_event: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class MetaBusinessPortfolio(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "meta_business_portfolios"
    __table_args__ = (UniqueConstraint("organization_id", "meta_business_id"),)

    meta_business_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(255))


class MetaMessagingAccount(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    """A WhatsApp Business Account (WABA). Meta's v5 docs call these Messaging Accounts."""

    __tablename__ = "meta_messaging_accounts"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        ForeignKeyConstraint(
            ["connection_id", "organization_id"],
            ["meta_connections.id", "meta_connections.organization_id"],
            ondelete="RESTRICT",
        ),
        Index(
            "uq_meta_messaging_accounts_connected",
            "meta_waba_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    connection_id: Mapped[UUID] = mapped_column(index=True)
    business_portfolio_id: Mapped[UUID | None]
    meta_waba_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str | None] = mapped_column(String(255))
    currency: Mapped[str | None] = mapped_column(String(8))
    timezone_id: Mapped[str | None] = mapped_column(String(16))
    template_namespace: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[AssetStatus] = mapped_column(
        str_enum_column_type(AssetStatus, "meta_asset_status"), default=AssetStatus.ACTIVE
    )
    webhook_subscribed_at: Mapped[datetime | None]
    webhook_verified_at: Mapped[datetime | None]
    assets_synced_at: Mapped[datetime | None]
    templates_synced_at: Mapped[datetime | None]
    last_sync_error: Mapped[str | None] = mapped_column(String(500))


class MetaWhatsAppAccount(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    """A WhatsApp Account (WAAC) as reported by Embedded Signup v5 (``primary_waac_ids``).

    ``verified`` stays false until a supported Meta API confirms it (spec section 7.3).
    """

    __tablename__ = "meta_whatsapp_accounts"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("organization_id", "meta_waac_id"),
    )

    meta_waac_id: Mapped[str] = mapped_column(String(64))
    verified: Mapped[bool] = mapped_column(default=False, server_default="false")


class MetaAccountLink(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "meta_account_links"
    __table_args__ = (
        UniqueConstraint("messaging_account_id", "whatsapp_account_id"),
        ForeignKeyConstraint(
            ["messaging_account_id", "organization_id"],
            ["meta_messaging_accounts.id", "meta_messaging_accounts.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["whatsapp_account_id", "organization_id"],
            ["meta_whatsapp_accounts.id", "meta_whatsapp_accounts.organization_id"],
            ondelete="RESTRICT",
        ),
    )

    messaging_account_id: Mapped[UUID] = mapped_column(index=True)
    whatsapp_account_id: Mapped[UUID] = mapped_column(index=True)


class MetaPhoneNumber(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "meta_phone_numbers"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        ForeignKeyConstraint(
            ["messaging_account_id", "organization_id"],
            ["meta_messaging_accounts.id", "meta_messaging_accounts.organization_id"],
            ondelete="RESTRICT",
        ),
        Index(
            "uq_meta_phone_numbers_connected",
            "meta_phone_number_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    messaging_account_id: Mapped[UUID] = mapped_column(index=True)
    meta_phone_number_id: Mapped[str] = mapped_column(String(64), index=True)
    display_phone_number: Mapped[str] = mapped_column(String(32))
    verified_name: Mapped[str | None] = mapped_column(String(255))
    meta_status: Mapped[str | None] = mapped_column(String(32))
    quality_rating: Mapped[str | None] = mapped_column(String(16))
    platform_type: Mapped[str | None] = mapped_column(String(32))
    code_verification_status: Mapped[str | None] = mapped_column(String(32))
    messaging_limit_tier: Mapped[str | None] = mapped_column(String(32))
    is_coexistence: Mapped[bool] = mapped_column(default=False, server_default="false")
    # Meta documents a fixed 20 messages/second for Coexistence numbers (spec section 7.5).
    max_messages_per_second: Mapped[int | None]
    status: Mapped[AssetStatus] = mapped_column(
        str_enum_column_type(AssetStatus, "meta_asset_status"), default=AssetStatus.ACTIVE
    )
    # Local kill switch. Checked by the sender before every Meta call (spec section 24.4).
    sending_paused: Mapped[bool] = mapped_column(default=False, server_default="false")
    registered_at: Mapped[datetime | None]
    registration_pin_ciphertext: Mapped[str | None] = mapped_column(Text)
    coexistence_sync_state: Mapped[SyncState] = mapped_column(
        str_enum_column_type(SyncState, "meta_sync_state"), default=SyncState.NOT_APPLICABLE
    )
    coexistence_sync_deadline_at: Mapped[datetime | None]
    synced_at: Mapped[datetime | None]


class MetaTemplate(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "meta_templates"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("messaging_account_id", "meta_template_id"),
        ForeignKeyConstraint(
            ["messaging_account_id", "organization_id"],
            ["meta_messaging_accounts.id", "meta_messaging_accounts.organization_id"],
            ondelete="RESTRICT",
        ),
        Index("ix_meta_templates_account_name", "messaging_account_id", "name", "language"),
    )

    messaging_account_id: Mapped[UUID] = mapped_column(index=True)
    meta_template_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(16))
    category: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str | None] = mapped_column(String(32))
    quality_score: Mapped[str | None] = mapped_column(String(16))
    parameter_format: Mapped[str | None] = mapped_column(String(16))
    components: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    content_hash: Mapped[str] = mapped_column(String(64))
    synced_at: Mapped[datetime]
    removed_at: Mapped[datetime | None]  # no longer returned by Meta (deleted there)

    @property
    def is_sendable(self) -> bool:
        return self.status == "APPROVED" and self.removed_at is None


class MetaTemplateSnapshot(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """The exact template content at a point in time. A bulk run stores the snapshot ID it
    launched with, so a later edit in Meta cannot change what a report says was sent."""

    __tablename__ = "meta_template_snapshots"
    __table_args__ = (
        UniqueConstraint("template_id", "content_hash"),
        UniqueConstraint("id", "organization_id"),  # bulk runs point at it (Phase 8)
        ForeignKeyConstraint(
            ["template_id", "organization_id"],
            ["meta_templates.id", "meta_templates.organization_id"],
            ondelete="RESTRICT",
        ),
    )

    template_id: Mapped[UUID] = mapped_column(index=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    captured_at: Mapped[datetime]
