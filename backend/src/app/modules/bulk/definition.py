"""What a bulk job says, as data: who it goes to, from which number, with which template and
how each of the template's body variables is filled (spec section 13).

A job's settings are plain JSON checked by these Pydantic models. Every variable is one of a
few fixed sources (fixed text, the contact's name, or one of the contact's custom fields), so
nothing in a job runs code.

``schema_version`` is stored with every version, so a later change to these shapes can
migrate old versions instead of guessing what they meant.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

DEFINITION_SCHEMA_VERSION = 1

MAX_VARIABLES = 20  # the same cap as a reply template in an automation rule
MAX_AUDIENCE_TAGS = 50
MAX_AUDIENCE_CONTACTS = 1000  # pick more people with a tag instead
MAX_PARAMETER_LENGTH = 1024  # Meta's limit for one body parameter

FixedText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PARAMETER_LENGTH)
]
Fallback = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PARAMETER_LENGTH)
]
FieldKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TextVariable(_Shape):
    """The same words for everyone."""

    source: Literal["text"] = "text"
    value: FixedText


class ContactNameVariable(_Shape):
    """The contact's name; ``fallback`` when the contact has none. Without a fallback, a
    contact with no name is left out of the run (reason ``missing_variable``)."""

    source: Literal["contact_name"] = "contact_name"
    fallback: Fallback | None = None


class CustomFieldVariable(_Shape):
    """One of the contact's custom fields, by key; ``fallback`` when it is empty."""

    source: Literal["custom_field"] = "custom_field"
    key: FieldKey
    fallback: Fallback | None = None


Variable = Annotated[
    TextVariable | ContactNameVariable | CustomFieldVariable, Field(discriminator="source")
]


class Audience(_Shape):
    """Contacts matching ANY of the selectors, minus anyone with an excluded tag."""

    all_contacts: bool = False
    tag_ids: list[UUID] = Field(default_factory=list, max_length=MAX_AUDIENCE_TAGS)
    contact_ids: list[UUID] = Field(default_factory=list, max_length=MAX_AUDIENCE_CONTACTS)
    exclude_tag_ids: list[UUID] = Field(default_factory=list, max_length=MAX_AUDIENCE_TAGS)

    @model_validator(mode="after")
    def _picks_someone(self) -> Audience:
        if not (self.all_contacts or self.tag_ids or self.contact_ids):
            raise ValueError("pick all contacts, at least one tag or at least one contact")
        return self


class OptInPolicy(StrEnum):
    # Only numbers marked as opted in. The safe default: WhatsApp requires consent for
    # business-started messages, and an unknown status is not consent.
    OPTED_IN_ONLY = "opted_in_only"
    # Also numbers whose consent was never recorded (for organizations that collect consent
    # outside this app). Opted-out and suppressed numbers are never sent to either way.
    ALLOW_UNKNOWN = "allow_unknown"


class JobDefinition(_Shape):
    schema_version: Literal[1] = 1  # DEFINITION_SCHEMA_VERSION
    phone_number_id: UUID
    template_id: UUID
    # One per body placeholder of the template, in order ({{1}}, {{2}} ... or the named
    # parameters in the order the template lists them).
    variables: list[Variable] = Field(default_factory=list, max_length=MAX_VARIABLES)
    audience: Audience
    opt_in_policy: OptInPolicy = OptInPolicy.OPTED_IN_ONLY

    def custom_field_keys(self) -> set[str]:
        return {v.key for v in self.variables if isinstance(v, CustomFieldVariable)}

    def tag_ids(self) -> set[UUID]:
        return {*self.audience.tag_ids, *self.audience.exclude_tag_ids}
