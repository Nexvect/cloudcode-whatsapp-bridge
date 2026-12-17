"""Contacts, their phone numbers, identities, tags, custom fields, merges, and CSV jobs
(spec section 14, tables in 22.3; Phase 4 created contacts and identities, Phase 5 the rest).

Why identities are separate from phone numbers: one person can write from several WhatsApp
numbers, and Meta can identify a user by a business-scoped user ID (BSUID) without a phone
number (spec 9.5). Conversations hang off an identity, never off a bare phone number. A phone
number row is what the business knows (typed in, imported); an identity is what WhatsApp told us.

Every table here is tenant-owned (RLS). Child tables use composite foreign keys
``(parent_id, organization_id)`` so a row can never point into another organization.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class ContactStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    MERGED = "merged"  # folded into another contact; ``merged_into_id`` says which


class ContactSource(StrEnum):
    WHATSAPP_INBOUND = "whatsapp_inbound"  # created when an unknown customer wrote to us
    OUTBOUND = "outbound"  # created when we first messaged a number
    MANUAL = "manual"
    CSV_IMPORT = "csv_import"


class IdentityType(StrEnum):
    WA_ID = "wa_id"  # WhatsApp ID: the phone number in international digits, e.g. 923001234567
    BSUID = "bsuid"  # business-scoped user ID; may arrive without a phone number


class OptInStatus(StrEnum):
    """What the customer agreed to about marketing messages (spec 14). Bulk sends (Phase 8)
    skip ``opted_out``; ``unknown`` means nobody recorded an answer."""

    UNKNOWN = "unknown"
    OPTED_IN = "opted_in"
    OPTED_OUT = "opted_out"


class CustomFieldType(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"  # ISO 8601 calendar date, YYYY-MM-DD
    BOOLEAN = "boolean"


class Contact(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "contacts"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        CheckConstraint(
            "(status = 'merged') = (merged_into_id IS NOT NULL)", name="merged_has_target"
        ),
        CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="not_merged_self"),
        ForeignKeyConstraint(
            ["merged_into_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="RESTRICT",
        ),
        # Search (pg_trgm): "contains" matches on name and email stay fast on large tables.
        Index(
            "ix_contacts_display_name_trgm",
            "display_name",
            postgresql_using="gin",
            postgresql_ops={"display_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_contacts_email_trgm",
            "email",
            postgresql_using="gin",
            postgresql_ops={"email": "gin_trgm_ops"},
        ),
        Index("ix_contacts_org_email_lower", "organization_id", func.lower(text("email"))),
    )

    display_name: Mapped[str | None] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320))
    source: Mapped[ContactSource] = mapped_column(
        str_enum_column_type(ContactSource, "contact_source")
    )
    status: Mapped[ContactStatus] = mapped_column(
        str_enum_column_type(ContactStatus, "contact_status"), default=ContactStatus.ACTIVE
    )
    merged_into_id: Mapped[UUID | None] = mapped_column(index=True)
    merged_at: Mapped[datetime | None]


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


class ContactPhoneNumber(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    """A phone number the business holds for a contact, stored as E.164 (``+923001234567``).

    A number belongs to one contact per organization: that unique constraint is what stops an
    import, or two agents at once, from creating the same customer twice.
    """

    __tablename__ = "contact_phone_numbers"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("organization_id", "e164"),
        ForeignKeyConstraint(
            ["contact_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint("e164 ~ '^\\+[1-9][0-9]{6,14}$'", name="e164_format"),
        Index(
            "uq_contact_phone_numbers_primary",
            "contact_id",
            unique=True,
            postgresql_where=text("is_primary"),
        ),
        Index(
            "ix_contact_phone_numbers_e164_trgm",
            "e164",
            postgresql_using="gin",
            postgresql_ops={"e164": "gin_trgm_ops"},
        ),
    )

    contact_id: Mapped[UUID] = mapped_column(index=True)
    e164: Mapped[str] = mapped_column(String(16))
    label: Mapped[str | None] = mapped_column(String(64))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    opt_in_status: Mapped[OptInStatus] = mapped_column(
        str_enum_column_type(OptInStatus, "contact_opt_in_status"),
        default=OptInStatus.UNKNOWN,
        server_default=OptInStatus.UNKNOWN.value,
    )
    opt_in_changed_at: Mapped[datetime | None]
    # Suppressed: never message this number in bulk, whatever its opt-in says (a complaint,
    # a wrong number, a legal request). Set and cleared by people, never by an import.
    suppressed_at: Mapped[datetime | None]
    suppression_reason: Mapped[str | None] = mapped_column(String(255))


class Tag(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "tags"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        # Names are unique ignoring case: "VIP" and "vip" are the same tag.
        Index("uq_tags_org_name", "organization_id", func.lower(text("name")), unique=True),
    )

    name: Mapped[str] = mapped_column(String(64))
    color: Mapped[str | None] = mapped_column(String(7))  # "#rrggbb"


class ContactTag(TenantMixin, Base):
    __tablename__ = "contact_tags"
    __table_args__ = (
        ForeignKeyConstraint(
            ["contact_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tag_id", "organization_id"],
            ["tags.id", "tags.organization_id"],
            ondelete="CASCADE",
        ),
    )

    contact_id: Mapped[UUID] = mapped_column(primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CustomFieldDefinition(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    """A field the organization adds to every contact ("City", "Customer since").

    ``key`` is a stable machine name (``city``) used in CSV mappings and the API. Archiving a
    definition hides it and its values without deleting them.
    """

    __tablename__ = "custom_field_definitions"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("organization_id", "key"),
        CheckConstraint("key ~ '^[a-z][a-z0-9_]{0,47}$'", name="key_format"),
    )

    key: Mapped[str] = mapped_column(String(48))
    label: Mapped[str] = mapped_column(String(100))
    field_type: Mapped[CustomFieldType] = mapped_column(
        str_enum_column_type(CustomFieldType, "custom_field_type")
    )
    archived_at: Mapped[datetime | None]


class ContactCustomFieldValue(TenantMixin, Base):
    """One contact's value for one custom field, stored as normalized text.

    Text keeps the table simple and the CSV round trip exact. The definition's type decides how
    the text is validated and normalized (numbers as plain decimals, dates as YYYY-MM-DD,
    booleans as ``true``/``false``).
    """

    __tablename__ = "contact_custom_field_values"
    __table_args__ = (
        ForeignKeyConstraint(
            ["contact_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["definition_id", "organization_id"],
            ["custom_field_definitions.id", "custom_field_definitions.organization_id"],
            ondelete="CASCADE",
        ),
    )

    contact_id: Mapped[UUID] = mapped_column(primary_key=True)
    definition_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)
    value: Mapped[str] = mapped_column(String(1000))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ContactMergeEvent(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Append-only record of a merge: what moved from the merged contact to the kept one."""

    __tablename__ = "contact_merge_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["kept_contact_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["merged_contact_id", "organization_id"],
            ["contacts.id", "contacts.organization_id"],
            ondelete="RESTRICT",
        ),
    )

    kept_contact_id: Mapped[UUID] = mapped_column(index=True)
    merged_contact_id: Mapped[UUID] = mapped_column(index=True)
    # IDs of what moved, and the merged contact's fields before the merge.
    moved: Mapped[dict[str, object]]
    merged_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


# --- CSV import and export ----------------------------------------------------------------------


class ImportState(StrEnum):
    UPLOADED = "uploaded"  # file stored and its header read; waiting for a mapping
    QUEUED = "queued"  # confirmed; a worker will pick it up
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"  # the file itself could not be read; the reason is in ``error_code``
    CANCELLED = "cancelled"


class RowOutcome(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    SKIPPED = "skipped"
    FAILED = "failed"


class ImportJob(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "import_jobs"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        Index("ix_import_jobs_org_sha256", "organization_id", "sha256"),
        Index(
            "ix_import_jobs_unsettled",
            "state",
            "updated_at",
            postgresql_where=text("state IN ('queued', 'running')"),
        ),
        CheckConstraint(
            "processed_rows <= total_rows "
            "AND created_count + updated_count + skipped_count + failed_count = processed_rows",
            name="counts_add_up",
        ),
    )

    state: Mapped[ImportState] = mapped_column(
        str_enum_column_type(ImportState, "import_state"), default=ImportState.UPLOADED
    )
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    delimiter: Mapped[str] = mapped_column(String(1))
    headers: Mapped[list[str]] = mapped_column(JSONB)
    total_rows: Mapped[int] = mapped_column(Integer)
    mapping: Mapped[dict[str, object] | None]  # column header -> target, set on start
    options: Mapped[dict[str, object] | None]
    processed_rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    queued_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class ImportRowError(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """Why one row was skipped or failed. Created and updated rows are counted, not listed."""

    __tablename__ = "import_row_errors"
    __table_args__ = (
        ForeignKeyConstraint(
            ["job_id", "organization_id"],
            ["import_jobs.id", "import_jobs.organization_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("job_id", "row_number"),
    )

    job_id: Mapped[UUID] = mapped_column(index=True)
    row_number: Mapped[int] = mapped_column(Integer)  # 1 = first data row after the header
    outcome: Mapped[RowOutcome] = mapped_column(
        str_enum_column_type(RowOutcome, "import_row_outcome")
    )
    error_code: Mapped[str] = mapped_column(String(64))
    column: Mapped[str | None] = mapped_column(String(255))
    # The offending cell, shortened and made inert (see ``csv_io.sanitize_excerpt``).
    value_excerpt: Mapped[str | None] = mapped_column(String(120))


class ExportState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    EXPIRED = "expired"  # the file was deleted after its retention time


class ExportJob(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "export_jobs"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        Index(
            "ix_export_jobs_unsettled",
            "state",
            "updated_at",
            postgresql_where=text("state IN ('queued', 'running', 'completed')"),
        ),
        CheckConstraint(
            "(state = 'completed') = (storage_key IS NOT NULL AND expires_at IS NOT NULL)",
            name="completed_has_file",
        ),
    )

    state: Mapped[ExportState] = mapped_column(
        str_enum_column_type(ExportState, "export_state"), default=ExportState.QUEUED
    )
    # The filter as it was when the export was asked for, and that moment: the file holds
    # the contacts that matched then, not what matches when the worker runs.
    filters: Mapped[dict[str, object]]
    snapshot_at: Mapped[datetime]
    row_count: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    expires_at: Mapped[datetime | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    finished_at: Mapped[datetime | None]
