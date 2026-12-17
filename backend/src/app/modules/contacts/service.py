"""Finding or creating the contact behind a WhatsApp sender.

Called for every inbound message, possibly by several workers at once for the same new
customer. The unique constraint on identities is the real guard: if two workers race, one
insert loses, and it re-reads the winner's row instead of failing.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.contacts.models import (
    Contact,
    ContactChannelIdentity,
    ContactPhoneNumber,
    ContactSource,
    ContactTag,
    IdentityType,
    Tag,
)

_MAX_WA_ID_DIGITS = 20


@dataclass(frozen=True, slots=True)
class IdentityRef:
    id: UUID
    contact_id: UUID
    identifier_type: IdentityType
    identifier_value: str
    profile_name: str | None


def normalize_wa_id(value: str) -> str | None:
    """WhatsApp IDs are international phone digits. ``+92 300-1234567`` → ``923001234567``."""
    digits = "".join(ch for ch in value if ch.isdigit())
    if not 7 <= len(digits) <= _MAX_WA_ID_DIGITS:  # noqa: PLR2004
        return None
    return digits


def _ref(identity: ContactChannelIdentity) -> IdentityRef:
    return IdentityRef(
        id=identity.id,
        contact_id=identity.contact_id,
        identifier_type=identity.identifier_type,
        identifier_value=identity.identifier_value,
        profile_name=identity.profile_name,
    )


def _find(
    session: Session, organization_id: UUID, kind: IdentityType, value: str
) -> ContactChannelIdentity | None:
    return session.scalars(
        select(ContactChannelIdentity).where(
            ContactChannelIdentity.organization_id == organization_id,
            ContactChannelIdentity.channel == "whatsapp",
            ContactChannelIdentity.identifier_type == kind,
            ContactChannelIdentity.identifier_value == value,
        )
    ).one_or_none()


def _insert_identity(
    session: Session,
    organization_id: UUID,
    contact_id: UUID,
    kind: IdentityType,
    value: str,
    profile_name: str | None,
) -> ContactChannelIdentity:
    """Insert inside a SAVEPOINT, so losing a race does not abort the whole transaction."""
    identity = ContactChannelIdentity(
        organization_id=organization_id,
        contact_id=contact_id,
        identifier_type=kind,
        identifier_value=value,
        profile_name=profile_name,
    )
    try:
        with session.begin_nested():
            session.add(identity)
    except IntegrityError:
        winner = _find(session, organization_id, kind, value)
        if winner is None:  # pragma: no cover  # the conflict was not on this value
            raise
        return winner
    return identity


def resolve_whatsapp_identity(
    session: Session,
    organization_id: UUID,
    *,
    wa_id: str | None,
    bsuid: str | None,
    profile_name: str | None,
    source: ContactSource = ContactSource.WHATSAPP_INBOUND,
) -> IdentityRef:
    """Return the identity to use for this customer, creating contact/identities if needed.

    Preference: the WA_ID identity when Meta sent a phone number, else the BSUID identity.
    When both arrive, both are stored on the same contact, so later messages that carry only
    one of them still find this customer.
    """
    wa_id = normalize_wa_id(wa_id) if wa_id else None
    if wa_id is None and not bsuid:
        raise ValueError("a WhatsApp identity needs a wa_id or a bsuid")

    by_wa = _find(session, organization_id, IdentityType.WA_ID, wa_id) if wa_id else None
    by_bsuid = _find(session, organization_id, IdentityType.BSUID, bsuid) if bsuid else None
    existing = by_wa or by_bsuid

    if existing is not None:
        contact_id = existing.contact_id
    elif wa_id and (holder := _phone_holder(session, organization_id, wa_id)) is not None:
        contact_id = holder  # a contact typed in or imported with this number: same customer
    else:
        contact = Contact(organization_id=organization_id, display_name=profile_name, source=source)
        session.add(contact)
        session.flush()
        contact_id = contact.id

    if wa_id and by_wa is None:
        by_wa = _insert_identity(
            session, organization_id, contact_id, IdentityType.WA_ID, wa_id, profile_name
        )
    if bsuid and by_bsuid is None:
        by_bsuid = _insert_identity(
            session, organization_id, contact_id, IdentityType.BSUID, bsuid, profile_name
        )

    primary = by_wa or by_bsuid
    assert primary is not None  # noqa: S101  # guaranteed by the checks above
    if profile_name and primary.profile_name != profile_name:
        primary.profile_name = profile_name  # customers rename themselves; keep the latest
    session.flush()
    return _ref(primary)


def _phone_holder(session: Session, organization_id: UUID, wa_id: str) -> UUID | None:
    return session.scalar(
        select(ContactPhoneNumber.contact_id).where(
            ContactPhoneNumber.organization_id == organization_id,
            ContactPhoneNumber.e164 == "+" + wa_id,
        )
    )


def get_identity(session: Session, organization_id: UUID, identity_id: UUID) -> IdentityRef | None:
    identity = session.scalars(
        select(ContactChannelIdentity).where(
            ContactChannelIdentity.organization_id == organization_id,
            ContactChannelIdentity.id == identity_id,
        )
    ).one_or_none()
    return _ref(identity) if identity else None


def get_identities(
    session: Session, organization_id: UUID, identity_ids: set[UUID]
) -> dict[UUID, IdentityRef]:
    if not identity_ids:
        return {}
    rows = session.scalars(
        select(ContactChannelIdentity).where(
            ContactChannelIdentity.organization_id == organization_id,
            ContactChannelIdentity.id.in_(identity_ids),
        )
    ).all()
    return {row.id: _ref(row) for row in rows}


def existing_tag_ids(session: Session, organization_id: UUID, ids: set[UUID]) -> set[UUID]:
    """Which of these tags exist in the organization."""
    if not ids:
        return set()
    return set(
        session.scalars(
            select(Tag.id).where(Tag.organization_id == organization_id, Tag.id.in_(ids))
        )
    )


def contact_tag_ids(session: Session, organization_id: UUID, contact_id: UUID) -> frozenset[UUID]:
    """The tags on one contact."""
    return frozenset(
        session.scalars(
            select(ContactTag.tag_id).where(
                ContactTag.organization_id == organization_id, ContactTag.contact_id == contact_id
            )
        )
    )
