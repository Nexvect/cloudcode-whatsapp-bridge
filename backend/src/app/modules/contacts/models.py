"""Contacts and their channel identities (spec section 14, tables in 22.3).

Phase 4 creates only what inbound messaging needs: a contact and the WhatsApp identities that
point to it. Phase 5 adds phone numbers, tags, custom fields, CSV import and merging.

Why identities are separate from contacts: one person can write from several WhatsApp numbers,
and Meta can identify a user by a business-scoped user ID (BSUID) without a phone number
(spec 9.5). Conversations hang off an identity, never off a bare phone number.
"""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from sqlalchemy import ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class ContactStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class ContactSource(StrEnum):
    WHATSAPP_INBOUND = "whatsapp_inbound"  # created when an unknown customer wrote to us
    OUTBOUND = "outbound"  # created when we first messaged a number
    MANUAL = "manual"
    CSV_IMPORT = "csv_import"


class IdentityType(StrEnum):
    WA_ID = "wa_id"  # WhatsApp ID: the phone number in international digits, e.g. 923001234567
    BSUID = "bsuid"  # business-scoped user ID; may arrive without a phone number


class Contact(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("id", "organization_id"),)

    display_name: Mapped[str | None] = mapped_column(String(255))
    source: Mapped[ContactSource] = mapped_column(
        str_enum_column_type(ContactSource, "contact_source")
    )
    status: Mapped[ContactStatus] = mapped_column(
        str_enum_column_type(ContactStatus, "contact_status"), default=ContactStatus.ACTIVE
    )


class ContactChannelIdentity(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "contact_channel_identities"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        # One identity value belongs to exactly one contact per organization.
        UniqueConstraint("organization_id", "channel", "identifier_type", "identifier_value"),
        ForeignKeyConstraint(
            ["contact_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="RESTRICT",
        ),
    )

    contact_id: Mapped[UUID] = mapped_column(index=True)
    channel: Mapped[str] = mapped_column(String(16), default="whatsapp")
    identifier_type: Mapped[IdentityType] = mapped_column(
        str_enum_column_type(IdentityType, "contact_identity_type")
    )
    identifier_value: Mapped[str] = mapped_column(String(128))
    # The name the customer set in WhatsApp ("profile.name"). Not verified; display only.
    profile_name: Mapped[str | None] = mapped_column(String(255))
