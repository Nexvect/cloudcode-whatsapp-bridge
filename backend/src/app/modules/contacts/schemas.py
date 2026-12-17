"""API shapes for contacts, phones, tags, custom fields, duplicates, imports and exports."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from app.modules.contacts.csv_io import EMAIL_PATTERN
from app.modules.contacts.models import (
    ContactSource,
    ContactStatus,
    CustomFieldType,
    ExportState,
    IdentityType,
    ImportState,
    OptInStatus,
    RowOutcome,
)
from app.modules.contacts.phones import is_supported_region

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
TagName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
FieldKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2}$")]


def _lower_email(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


EmailAddress = Annotated[
    str,
    BeforeValidator(_lower_email),
    StringConstraints(min_length=3, max_length=320, pattern=EMAIL_PATTERN),
]
MAX_PHONES = 10
MAX_TAGS = 50


def _check_country(value: str | None) -> str | None:
    if value is None:
        return None
    if not is_supported_region(value):
        msg = "unknown country code"
        raise ValueError(msg)
    return value.upper()


# --- phones, identities, tags, fields --------------------------------------------------------


class PhoneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    e164: str
    label: str | None
    is_primary: bool
    opt_in_status: OptInStatus
    opt_in_changed_at: datetime | None
    suppressed_at: datetime | None
    suppression_reason: str | None


class PhoneCreate(BaseModel):
    number: str = Field(max_length=64, description="Any common format; E.164 (+923001234567) best.")
    default_country: Country | None = Field(
        default=None, description="ISO country (e.g. PK) for numbers written without +."
    )
    label: Label | None = None
    is_primary: bool = False
    opt_in_status: OptInStatus = OptInStatus.UNKNOWN

    _country = field_validator("default_country")(_check_country)


class PhoneUpdate(BaseModel):
    label: Label | None = None
    is_primary: Literal[True] | None = Field(
        default=None, description="Make this the primary number (the others stop being primary)."
    )
    opt_in_status: OptInStatus | None = None
    suppressed: bool | None = Field(default=None, description="Never send bulk messages here.")
    suppression_reason: Annotated[str, StringConstraints(max_length=255)] | None = None


class IdentityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    identifier_type: IdentityType
    identifier_value: str
    profile_name: str | None


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    color: str | None


class TagCreate(BaseModel):
    name: TagName
    color: Color | None = None


class TagUpdate(BaseModel):
    name: TagName | None = None
    color: Color | None = None


class CustomFieldRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key: str
    label: str
    field_type: CustomFieldType
    archived_at: datetime | None


class CustomFieldCreate(BaseModel):
    key: FieldKey = Field(description="Stable machine name, e.g. `city`. Cannot be changed.")
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    field_type: CustomFieldType


class CustomFieldUpdate(BaseModel):
    label: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None
    archived: bool | None = None


# --- contacts --------------------------------------------------------------------------------


class ContactSummary(BaseModel):
    id: UUID
    display_name: str | None
    email: str | None
    status: ContactStatus
    source: ContactSource
    primary_phone: str | None
    tags: list[TagRead]
    created_at: datetime
    updated_at: datetime


class ContactRead(ContactSummary):
    merged_into_id: UUID | None
    merged_at: datetime | None
    phones: list[PhoneRead]
    identities: list[IdentityRead]
    custom_fields: dict[str, str] = Field(description="Field key → value (active fields only).")


class ContactCreate(BaseModel):
    display_name: Name | None = None
    email: EmailAddress | None = None
    phones: list[PhoneCreate] = Field(default_factory=list, max_length=MAX_PHONES)
    tag_ids: list[UUID] = Field(default_factory=list, max_length=MAX_TAGS)
    custom_fields: dict[str, str] = Field(default_factory=dict, max_length=100)


class ContactUpdate(BaseModel):
    """Only the fields sent are changed; send ``null`` to clear a name or email."""

    display_name: Name | None = None
    email: EmailAddress | None = None
    status: Literal[ContactStatus.ACTIVE, ContactStatus.ARCHIVED] | None = None


class ContactTagsSet(BaseModel):
    tag_ids: list[UUID] = Field(max_length=MAX_TAGS)


class CustomFieldValuesSet(BaseModel):
    values: dict[str, str | None] = Field(
        max_length=100, description="Field key → value; null or empty clears it."
    )


class ContactFilter(BaseModel):
    """The filters a contact list or an export accepts (an allowlist: nothing else)."""

    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = Field(
        default=None, description="Part of a name, email or phone number."
    )
    tag_id: UUID | None = None
    status: ContactStatus | None = Field(
        default=None, description="Default: active and archived (merged contacts are hidden)."
    )


class DuplicateGroup(BaseModel):
    reason: Literal["phone", "email"]
    value: str
    contacts: list[ContactSummary]


class MergeRequest(BaseModel):
    merge_contact_id: UUID = Field(
        description="The contact folded into this one. It stays readable, marked as merged."
    )


class MergeResult(BaseModel):
    contact: ContactRead
    merged_contact_id: UUID
    moved_phones: int
    moved_identities: int
    added_tags: int
    filled_custom_fields: int


# --- imports ---------------------------------------------------------------------------------

ImportTarget = Annotated[
    str,
    StringConstraints(
        pattern=r"^(ignore|display_name|email|phone|opt_in_status|tags|custom:[a-z][a-z0-9_]{0,47})$"
    ),
]


class ImportOptions(BaseModel):
    update_existing: bool = Field(
        default=True,
        description="A row whose phone number already belongs to a contact updates that "
        "contact (empty cells never erase anything). If false, such rows are skipped.",
    )
    default_country: Country | None = Field(
        default=None, description="ISO country (e.g. PK) for numbers written without +."
    )
    tag_ids: list[UUID] = Field(
        default_factory=list, max_length=10, description="Tags added to every imported contact."
    )

    _country = field_validator("default_country")(_check_country)


class ImportMapping(BaseModel):
    columns: dict[str, ImportTarget] = Field(
        max_length=50,
        description="CSV header → `display_name`, `email`, `phone`, `opt_in_status`, `tags` "
        "(separated by `;` or `|`), `custom:<key>` or `ignore`. Unlisted columns are ignored. "
        "At least one column must be `phone`; several may be.",
    )
    options: ImportOptions = Field(default_factory=ImportOptions)


class ImportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    state: ImportState
    filename: str
    size_bytes: int
    headers: list[str]
    total_rows: int
    mapping: dict[str, object] | None
    options: dict[str, object] | None
    processed_rows: int
    created_count: int
    updated_count: int
    skipped_count: int
    failed_count: int
    error_code: str | None
    created_at: datetime
    queued_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None


class ImportUploaded(ImportRead):
    suggested_mapping: dict[str, str] = Field(
        description="A guess from the header names; check it before starting."
    )


class PreviewRow(BaseModel):
    row_number: int
    outcome: RowOutcome
    error_code: str | None = None
    column: str | None = None
    contact_id: UUID | None = Field(default=None, description="The contact a row would update.")
    values: dict[str, str] = Field(description="Normalized values the row would write.")


class ImportPreview(BaseModel):
    rows: list[PreviewRow]


class ImportRowErrorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    row_number: int
    outcome: RowOutcome
    error_code: str
    column: str | None
    value_excerpt: str | None


# --- exports ---------------------------------------------------------------------------------


class ExportCreate(BaseModel):
    filters: ContactFilter = Field(default_factory=ContactFilter)


class ExportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    state: ExportState
    filters: dict[str, object]
    snapshot_at: datetime
    row_count: int | None
    size_bytes: int | None
    expires_at: datetime | None
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None


class DownloadLink(BaseModel):
    url: str
    expires_at: datetime
