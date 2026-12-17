"""Finding duplicate contacts and merging two of them (spec 14).

Duplicates are contacts (not merged) that share:

* a phone number: one holds it as a phone row and the other as a WhatsApp identity. This
  happens when a customer was typed in or imported, and later wrote to us before anyone
  linked the two. (Two phone rows can never share a number: a unique constraint stops it.)
* an email address, ignoring case.

Merging folds the *merged* contact into the *kept* one, in one transaction, with both rows
locked (in ID order, so two opposite merges cannot deadlock):

* phone numbers and WhatsApp identities move (the kept contact's primary number stays primary);
* tags are combined;
* custom field values: the kept contact's values win, the merged one's fill the gaps;
* name and email: filled in on the kept contact only where it has none;
* the merged contact stays, as ``merged`` with ``merged_into_id``, so links to it still work;
* a ``contact_merge_events`` row records what moved, and the merge is audited;
* an outbox event tells messaging to move the merged contact's conversations.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, func, literal, select, union_all, update
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.infrastructure import outbox
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.contacts.events import CONTACTS_MERGED
from app.modules.contacts.exceptions import ContactNotFoundError, MergeNotAllowedError
from app.modules.contacts.models import (
    Contact,
    ContactChannelIdentity,
    ContactCustomFieldValue,
    ContactMergeEvent,
    ContactPhoneNumber,
    ContactStatus,
    ContactTag,
    IdentityType,
)
from app.modules.contacts.records import add_tags, set_field_value, summaries
from app.modules.contacts.schemas import DuplicateGroup

MAX_GROUPS = 100


def find_duplicates(
    session: Session, organization_id: UUID, *, limit: int = MAX_GROUPS
) -> list[DuplicateGroup]:
    live = and_(Contact.organization_id == organization_id, Contact.status != ContactStatus.MERGED)
    phone_keys = union_all(
        select(
            func.substr(ContactPhoneNumber.e164, 2).label("key"),
            ContactPhoneNumber.contact_id.label("contact_id"),
        ).where(ContactPhoneNumber.organization_id == organization_id),
        select(
            ContactChannelIdentity.identifier_value.label("key"),
            ContactChannelIdentity.contact_id.label("contact_id"),
        ).where(
            ContactChannelIdentity.organization_id == organization_id,
            ContactChannelIdentity.identifier_type == IdentityType.WA_ID,
        ),
    ).subquery()
    phone_groups = select(
        literal("phone").label("reason"), phone_keys.c.key, phone_keys.c.contact_id
    ).join(Contact, and_(Contact.id == phone_keys.c.contact_id, live))
    email_groups = select(
        literal("email").label("reason"), func.lower(Contact.email).label("key"), Contact.id
    ).where(live, Contact.email.is_not(None))
    candidates = union_all(phone_groups, email_groups).subquery()
    grouped = session.execute(
        select(
            candidates.c.reason,
            candidates.c.key,
            func.array_agg(func.distinct(candidates.c.contact_id)),
        )
        .group_by(candidates.c.reason, candidates.c.key)
        .having(func.count(func.distinct(candidates.c.contact_id)) > 1)
        .order_by(candidates.c.reason.desc(), candidates.c.key)
        .limit(limit)
    ).all()
    ids = {contact_id for _, _, members in grouped for contact_id in members}
    contacts = {
        contact.id: contact
        for contact in session.scalars(
            select(Contact).where(Contact.organization_id == organization_id, Contact.id.in_(ids))
        )
    }
    by_id = {
        summary.id: summary
        for summary in summaries(session, organization_id, list(contacts.values()))
    }
    return [
        DuplicateGroup(
            reason=reason,
            value=f"+{key}" if reason == "phone" else key,
            contacts=[by_id[contact_id] for contact_id in sorted(members)],
        )
        for reason, key, members in grouped
    ]


@dataclass(frozen=True, slots=True)
class MergeOutcome:
    kept: Contact
    merged_contact_id: UUID
    moved_phones: int
    moved_identities: int
    added_tags: int
    filled_custom_fields: int


def merge_contacts(
    session: Session,
    organization_id: UUID,
    *,
    keep_id: UUID,
    merge_id: UUID,
    actor: AuditActor,
) -> MergeOutcome:
    if keep_id == merge_id:
        raise MergeNotAllowedError(details={"reason": "same_contact"})
    locked = {
        contact.id: contact
        for contact in session.scalars(
            select(Contact)
            .where(Contact.organization_id == organization_id, Contact.id.in_([keep_id, merge_id]))
            .order_by(Contact.id)
            .with_for_update()
        )
    }
    kept, merged = locked.get(keep_id), locked.get(merge_id)
    if kept is None or merged is None:
        raise ContactNotFoundError
    if ContactStatus.MERGED in (kept.status, merged.status):
        raise MergeNotAllowedError(details={"reason": "already_merged"})

    before = {
        "display_name": merged.display_name,
        "email": merged.email,
        "status": merged.status.value,
    }

    phone_ids = list(
        session.scalars(
            update(ContactPhoneNumber)
            .where(
                ContactPhoneNumber.organization_id == organization_id,
                ContactPhoneNumber.contact_id == merge_id,
            )
            .values(contact_id=keep_id, is_primary=False)
            .returning(ContactPhoneNumber.id)
        )
    )
    session.flush()
    if phone_ids and not session.scalar(
        select(func.count()).where(
            ContactPhoneNumber.organization_id == organization_id,
            ContactPhoneNumber.contact_id == keep_id,
            ContactPhoneNumber.is_primary.is_(True),
        )
    ):
        session.execute(
            update(ContactPhoneNumber)
            .where(ContactPhoneNumber.id == min(phone_ids))
            .values(is_primary=True)
        )

    identity_ids = list(
        session.scalars(
            update(ContactChannelIdentity)
            .where(
                ContactChannelIdentity.organization_id == organization_id,
                ContactChannelIdentity.contact_id == merge_id,
            )
            .values(contact_id=keep_id)
            .returning(ContactChannelIdentity.id)
        )
    )

    merged_tags = list(
        session.scalars(
            select(ContactTag.tag_id).where(
                ContactTag.organization_id == organization_id, ContactTag.contact_id == merge_id
            )
        )
    )
    added_tags = add_tags(session, organization_id, keep_id, merged_tags)

    kept_fields = set(
        session.scalars(
            select(ContactCustomFieldValue.definition_id).where(
                ContactCustomFieldValue.organization_id == organization_id,
                ContactCustomFieldValue.contact_id == keep_id,
            )
        )
    )
    filled: list[UUID] = []
    for definition_id, value in session.execute(
        select(ContactCustomFieldValue.definition_id, ContactCustomFieldValue.value).where(
            ContactCustomFieldValue.organization_id == organization_id,
            ContactCustomFieldValue.contact_id == merge_id,
        )
    ).all():
        if definition_id not in kept_fields:
            set_field_value(session, organization_id, keep_id, definition_id, value)
            filled.append(definition_id)

    filled_contact_fields: list[str] = []
    if not kept.display_name and merged.display_name:
        kept.display_name = merged.display_name
        filled_contact_fields.append("display_name")
    if not kept.email and merged.email:
        kept.email = merged.email
        filled_contact_fields.append("email")
    if kept.status is ContactStatus.ARCHIVED and merged.status is ContactStatus.ACTIVE:
        kept.status = ContactStatus.ACTIVE  # the customer is still live: keep them visible

    now = utcnow()
    merged.status = ContactStatus.MERGED
    merged.merged_into_id = keep_id
    merged.merged_at = now
    session.flush()

    moved: dict[str, object] = {
        "phone_ids": [str(value) for value in phone_ids],
        "identity_ids": [str(value) for value in identity_ids],
        "tag_ids": [str(value) for value in merged_tags],
        "custom_field_ids": [str(value) for value in filled],
        "filled_contact_fields": filled_contact_fields,
        "merged_contact_before": before,
    }
    session.add(
        ContactMergeEvent(
            organization_id=organization_id,
            kept_contact_id=keep_id,
            merged_contact_id=merge_id,
            moved=moved,
            merged_by_user_id=actor.user_id,
        )
    )
    outbox.add_event(
        session,
        event_type=CONTACTS_MERGED,
        aggregate_type="contact",
        aggregate_id=keep_id,
        organization_id=organization_id,
        payload={"kept_contact_id": str(keep_id), "merged_contact_id": str(merge_id)},
    )
    record_audit(
        session,
        actor=actor,
        action="contacts.merged",
        organization_id=organization_id,
        entity_type="contact",
        entity_id=keep_id,
        summary={
            "merged_contact_id": str(merge_id),
            "phones": len(phone_ids),
            "identities": len(identity_ids),
            "tags_added": added_tags,
            "custom_fields_filled": len(filled),
        },
    )
    session.flush()
    return MergeOutcome(
        kept=kept,
        merged_contact_id=merge_id,
        moved_phones=len(phone_ids),
        moved_identities=len(identity_ids),
        added_tags=added_tags,
        filled_custom_fields=len(filled),
    )


def merge_history(
    session: Session, organization_id: UUID, contact_id: UUID
) -> list[ContactMergeEvent]:
    rows = session.scalars(
        select(ContactMergeEvent)
        .where(
            ContactMergeEvent.organization_id == organization_id,
            (ContactMergeEvent.kept_contact_id == contact_id)
            | (ContactMergeEvent.merged_contact_id == contact_id),
        )
        .order_by(ContactMergeEvent.id.desc())
    )
    return list(rows)
