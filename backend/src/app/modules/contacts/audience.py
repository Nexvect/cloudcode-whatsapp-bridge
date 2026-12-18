"""Who a bulk send (Phase 8) would reach: contacts picked by tag, by ID or all, with the facts
the bulk module needs to decide who may receive a message.

The bulk module decides eligibility; this only reads. Each contact is reached on its primary
phone number (the lowest ID when none is marked primary).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.modules.contacts.models import (
    Contact,
    ContactCustomFieldValue,
    ContactPhoneNumber,
    ContactStatus,
    ContactTag,
    CustomFieldDefinition,
    OptInStatus,
)

_CHUNK = 1000


@dataclass(frozen=True, slots=True)
class AudienceMember:
    contact_id: UUID
    display_name: str | None
    e164: str | None  # None: the contact has no phone number
    opt_in_status: OptInStatus | None
    suppressed: bool
    has_excluded_tag: bool
    custom_fields: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Audience:
    members: list[AudienceMember]
    # Contacts asked for by ID that are archived, merged or not in this organization.
    unavailable_contact_ids: list[UUID]


def _chunks(values: list[UUID]) -> Iterable[list[UUID]]:
    for start in range(0, len(values), _CHUNK):
        yield values[start : start + _CHUNK]


def audience_members(  # one argument per audience option
    session: Session,
    organization_id: UUID,
    *,
    all_contacts: bool,
    tag_ids: Iterable[UUID],
    contact_ids: Iterable[UUID],
    exclude_tag_ids: Iterable[UUID],
    custom_field_keys: Iterable[str],
    limit: int,
) -> Audience:
    """Active contacts matching ANY selector, at most ``limit`` (the caller asks for one more
    than it accepts, to know there were too many). Ordered by contact ID, so the same audience
    always comes back in the same order."""
    tags = list(set(tag_ids))
    wanted = list(dict.fromkeys(contact_ids))
    query = select(Contact.id, Contact.display_name).where(
        Contact.organization_id == organization_id, Contact.status == ContactStatus.ACTIVE
    )
    if not all_contacts:
        selectors = []
        if tags:
            selectors.append(
                Contact.id.in_(
                    select(ContactTag.contact_id).where(
                        ContactTag.organization_id == organization_id, ContactTag.tag_id.in_(tags)
                    )
                )
            )
        if wanted:
            selectors.append(Contact.id.in_(wanted))
        if not selectors:
            return Audience(members=[], unavailable_contact_ids=[])
        query = query.where(or_(*selectors))
    rows = session.execute(query.order_by(Contact.id).limit(limit)).all()
    ids = [row[0] for row in rows]
    found = set(ids)
    unavailable = [contact_id for contact_id in wanted if contact_id not in found]
    if len(rows) >= limit:
        # Too many anyway: IDs past the limit are not "unavailable", just not looked at.
        unavailable = []

    phones: dict[UUID, ContactPhoneNumber] = {}
    excluded_tag_holders: set[UUID] = set()
    fields: dict[UUID, dict[str, str]] = {}
    exclude = list(set(exclude_tag_ids))
    keys = list(set(custom_field_keys))
    for chunk in _chunks(ids):
        for phone in session.scalars(
            select(ContactPhoneNumber)
            .where(
                ContactPhoneNumber.organization_id == organization_id,
                ContactPhoneNumber.contact_id.in_(chunk),
            )
            .order_by(ContactPhoneNumber.is_primary.desc(), ContactPhoneNumber.id)
        ):
            phones.setdefault(phone.contact_id, phone)  # the first one is the one to use
        if exclude:
            excluded_tag_holders.update(
                session.scalars(
                    select(ContactTag.contact_id).where(
                        ContactTag.organization_id == organization_id,
                        ContactTag.contact_id.in_(chunk),
                        ContactTag.tag_id.in_(exclude),
                    )
                )
            )
        if keys:
            for contact_id, key, value in session.execute(
                select(
                    ContactCustomFieldValue.contact_id,
                    CustomFieldDefinition.key,
                    ContactCustomFieldValue.value,
                )
                .join(
                    CustomFieldDefinition,
                    (CustomFieldDefinition.id == ContactCustomFieldValue.definition_id)
                    & (CustomFieldDefinition.organization_id == organization_id),
                )
                .where(
                    ContactCustomFieldValue.organization_id == organization_id,
                    ContactCustomFieldValue.contact_id.in_(chunk),
                    CustomFieldDefinition.key.in_(keys),
                    CustomFieldDefinition.archived_at.is_(None),
                )
            ):
                fields.setdefault(contact_id, {})[key] = value

    members = []
    for contact_id, display_name in rows:
        primary = phones.get(contact_id)
        members.append(
            AudienceMember(
                contact_id=contact_id,
                display_name=display_name,
                e164=primary.e164 if primary else None,
                opt_in_status=primary.opt_in_status if primary else None,
                suppressed=bool(primary and primary.suppressed_at is not None),
                has_excluded_tag=contact_id in excluded_tag_holders,
                custom_fields=fields.get(contact_id, {}),
            )
        )
    return Audience(members=members, unavailable_contact_ids=unavailable)


def active_custom_field_keys(session: Session, organization_id: UUID, keys: set[str]) -> set[str]:
    """Which of these custom field keys exist and are not archived."""
    if not keys:
        return set()
    return set(
        session.scalars(
            select(CustomFieldDefinition.key).where(
                CustomFieldDefinition.organization_id == organization_id,
                CustomFieldDefinition.key.in_(keys),
                CustomFieldDefinition.archived_at.is_(None),
            )
        )
    )


def contact_names(
    session: Session, organization_id: UUID, contact_ids: set[UUID]
) -> dict[UUID, str | None]:
    if not contact_ids:
        return {}
    return {
        row[0]: row[1]
        for row in session.execute(
            select(Contact.id, Contact.display_name).where(
                Contact.organization_id == organization_id, Contact.id.in_(contact_ids)
            )
        )
    }
