"""Request and response shapes for the organizations API.

Input schemas list exactly the fields a client may set (no mass assignment: a client cannot sneak
in ``status`` or ``id``). Output schemas list exactly what we expose. ORM objects never leave the
service layer.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from app.modules.organizations.models import OrganizationStatus


def _normalise_slug(value: object) -> object:
    # Runs BEFORE the pattern check (constraints are checked on the raw value otherwise).
    return value.strip().lower() if isinstance(value, str) else value


Slug = Annotated[
    str,
    BeforeValidator(_normalise_slug),
    StringConstraints(
        min_length=3,
        max_length=63,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    ),
]


class OrganizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown fields are an error, not ignored

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    slug: Slug = Field(description="URL-safe unique identifier, e.g. `ali-shoes`.")
    timezone: str = Field(default="UTC", description="IANA time zone, e.g. `Asia/Karachi`.")

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        if value not in available_timezones():
            msg = "Unknown time zone. Use an IANA name such as 'Asia/Karachi'."
            raise ValueError(msg)
        return value


class OrganizationUpdate(BaseModel):
    """Fields a Client Admin may change. Status changes are platform operations (Phase 9)."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ] = None
    timezone: str | None = Field(default=None, description="IANA time zone.")

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str | None) -> str | None:
        if value is not None and value not in available_timezones():
            msg = "Unknown time zone. Use an IANA name such as 'Asia/Karachi'."
            raise ValueError(msg)
        return value


class OrganizationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    status: OrganizationStatus
    timezone: str
    created_at: datetime
    updated_at: datetime
