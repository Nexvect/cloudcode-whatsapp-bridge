"""Who a job may send to, and why each left-out contact is left out.

Used twice with the same rules: by the preview (nothing saved) and when a run is prepared
(the result becomes the run's frozen recipient list). Checks run in this order, and a contact
gets the first reason that applies:

    contact_unavailable  asked for by ID, but archived, merged or not in this organization
    excluded_tag         has one of the job's excluded tags
    no_phone             has no phone number
    suppressed           the number is on the do-not-message list
    opted_out            the customer asked not to be messaged
    not_opted_in         no recorded consent (only under the "opted in only" policy)
    invalid_number       the number is not a usable WhatsApp ID
    duplicate            the same number is already in this run for another contact
    missing_variable     a template variable has no value and no fallback
    variable_too_long    a variable's value is longer than Meta accepts
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.bulk.definition import (
    MAX_PARAMETER_LENGTH,
    ContactNameVariable,
    JobDefinition,
    OptInPolicy,
    TextVariable,
)
from app.modules.contacts import AudienceMember, OptInStatus, audience_members, normalize_wa_id


class Exclusion(StrEnum):
    CONTACT_UNAVAILABLE = "contact_unavailable"
    EXCLUDED_TAG = "excluded_tag"
    NO_PHONE = "no_phone"
    SUPPRESSED = "suppressed"
    OPTED_OUT = "opted_out"
    NOT_OPTED_IN = "not_opted_in"
    INVALID_NUMBER = "invalid_number"
    DUPLICATE = "duplicate"
    MISSING_VARIABLE = "missing_variable"
    VARIABLE_TOO_LONG = "variable_too_long"


@dataclass(frozen=True, slots=True)
class Candidate:
    """One contact considered for the run, in send order."""

    contact_id: UUID
    display_name: str | None
    e164: str | None
    identity_key: str | None  # set only for contacts that will be sent to
    body_parameters: tuple[str, ...]
    exclusion: Exclusion | None


@dataclass(slots=True)
class Resolution:
    candidates: list[Candidate] = field(default_factory=list)
    too_many: bool = False  # more contacts match than one run may hold

    @property
    def eligible(self) -> list[Candidate]:
        return [c for c in self.candidates if c.exclusion is None]

    def exclusion_counts(self) -> dict[str, int]:
        counts = Counter(c.exclusion.value for c in self.candidates if c.exclusion is not None)
        return dict(sorted(counts.items()))


def _clean(value: str | None) -> str | None:
    """Meta rejects body parameters with new lines, tabs or runs of spaces: collapse them."""
    if value is None:
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def _parameters(
    definition: JobDefinition, member: AudienceMember
) -> tuple[tuple[str, ...], Exclusion | None]:
    values: list[str] = []
    for variable in definition.variables:
        value: str | None
        if isinstance(variable, TextVariable):
            value = _clean(variable.value)
        elif isinstance(variable, ContactNameVariable):
            value = _clean(member.display_name) or _clean(variable.fallback)
        else:
            value = _clean(member.custom_fields.get(variable.key)) or _clean(variable.fallback)
        if value is None:
            return (), Exclusion.MISSING_VARIABLE
        if len(value) > MAX_PARAMETER_LENGTH:
            return (), Exclusion.VARIABLE_TOO_LONG
        values.append(value)
    return tuple(values), None


def _consent(definition: JobDefinition, member: AudienceMember) -> Exclusion | None:
    if member.suppressed:
        return Exclusion.SUPPRESSED
    if member.opt_in_status is OptInStatus.OPTED_OUT:
        return Exclusion.OPTED_OUT
    if (
        definition.opt_in_policy is OptInPolicy.OPTED_IN_ONLY
        and member.opt_in_status is not OptInStatus.OPTED_IN
    ):
        return Exclusion.NOT_OPTED_IN
    return None


def resolve(
    session: Session, organization_id: UUID, definition: JobDefinition, *, max_recipients: int
) -> Resolution:
    audience = definition.audience
    found = audience_members(
        session,
        organization_id,
        all_contacts=audience.all_contacts,
        tag_ids=audience.tag_ids,
        contact_ids=audience.contact_ids,
        exclude_tag_ids=audience.exclude_tag_ids,
        custom_field_keys=definition.custom_field_keys(),
        limit=max_recipients + 1,
    )
    result = Resolution(too_many=len(found.members) > max_recipients)
    if result.too_many:
        return result

    for contact_id in found.unavailable_contact_ids:
        result.candidates.append(
            Candidate(contact_id, None, None, None, (), Exclusion.CONTACT_UNAVAILABLE)
        )
    seen: set[str] = set()
    for member in found.members:
        exclusion: Exclusion | None = None
        key: str | None = None
        parameters: tuple[str, ...] = ()
        if member.has_excluded_tag:
            exclusion = Exclusion.EXCLUDED_TAG
        elif member.e164 is None:
            exclusion = Exclusion.NO_PHONE
        else:
            exclusion = _consent(definition, member)
        if exclusion is None:
            key = normalize_wa_id(member.e164 or "")
            if key is None:
                exclusion = Exclusion.INVALID_NUMBER
            elif key in seen:
                exclusion, key = Exclusion.DUPLICATE, None
        if exclusion is None:
            parameters, exclusion = _parameters(definition, member)
        if exclusion is not None:
            key = None
        else:
            assert key is not None  # noqa: S101  # set above when nothing excluded the contact
            seen.add(key)
        result.candidates.append(
            Candidate(
                contact_id=member.contact_id,
                display_name=member.display_name,
                e164=member.e164,
                identity_key=key,
                body_parameters=parameters,
                exclusion=exclusion,
            )
        )
    return result
