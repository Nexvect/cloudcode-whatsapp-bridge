"""Contacts, their phone numbers, tags and custom field values: the everyday operations.

Rules kept here (not in the UI):

* A phone number belongs to one contact per organization. That includes a number WhatsApp
  already told us about (a WA_ID identity): adding it to a second contact is refused with the
  owner's ID, so the caller can open that contact or merge the two.
* A contact has at most one primary number; the first number added becomes primary, and when
  the primary is removed the oldest remaining number takes over.
* A merged contact is read-only. It stays readable so old links and conversations still work.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import ColumnElement, Select, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.contacts.csv_io import normalize_field_value
from app.modules.contacts.exceptions import (
    ContactNotEditableError,
    ContactNotFoundError,
    CustomFieldKeyTakenError,
    CustomFieldNotFoundError,
    InvalidCustomFieldValueError,
    InvalidPhoneNumberError,
    PhoneNumberInUseError,
    PhoneNumberNotFoundError,
    TagNameTakenError,
    TagNotFoundError,
)
from app.modules.contacts.models import (
    Contact,
    ContactChannelIdentity,
    ContactCustomFieldValue,
    ContactPhoneNumber,
    ContactSource,
    ContactStatus,
    ContactTag,
    CustomFieldDefinition,
    IdentityType,
    OptInStatus,
    Tag,
)
from app.modules.contacts.phones import PhoneProblem, normalize_phone, wa_id_from_e164
from app.modules.contacts.schemas import (
    ContactCreate,
    ContactFilter,
    ContactRead,
    ContactSummary,
    ContactUpdate,
    CustomFieldCreate,
    CustomFieldRead,
    CustomFieldUpdate,
    IdentityRead,
    PhoneCreate,
    PhoneRead,
    PhoneUpdate,
    TagCreate,
    TagRead,
    TagUpdate,
)

_LIKE_ESCAPE = str.maketrans({"%": "\\%", "_": "\\_", "\\": "\\\\"})
_PHONE_QUERY_CHARS = set("0123456789+-() ")
_MIN_PHONE_QUERY_DIGITS = 3


def _like(term: str) -> str:
    return f"%{term.translate(_LIKE_ESCAPE)}%"


# --- lookups shared with merge and import ------------------------------------------------------


def owner_of_number(session: Session, organization_id: UUID, e164: str) -> UUID | None:
    """The contact that holds this number, as a phone row or as a WhatsApp identity."""
    owner = session.scalar(
        select(ContactPhoneNumber.contact_id).where(
            ContactPhoneNumber.organization_id == organization_id,
            ContactPhoneNumber.e164 == e164,
        )
    )
    if owner is not None:
        return owner
    return session.scalar(
        select(ContactChannelIdentity.contact_id).where(
            ContactChannelIdentity.organization_id == organization_id,
            ContactChannelIdentity.identifier_type == IdentityType.WA_ID,
            ContactChannelIdentity.identifier_value == wa_id_from_e164(e164),
        )
    )


def tags_by_contact(
    session: Session, organization_id: UUID, contact_ids: Iterable[UUID]
) -> dict[UUID, list[TagRead]]:
    ids = set(contact_ids)
    result: dict[UUID, list[TagRead]] = {contact_id: [] for contact_id in ids}
    if not ids:
        return result
    rows = session.execute(
        select(ContactTag.contact_id, Tag)
        .join(
            Tag, (Tag.id == ContactTag.tag_id) & (Tag.organization_id == ContactTag.organization_id)
        )
        .where(ContactTag.organization_id == organization_id, ContactTag.contact_id.in_(ids))
        .order_by(func.lower(Tag.name))
    ).all()
    for contact_id, tag in rows:
        result[contact_id].append(TagRead.model_validate(tag))
    return result


def primary_phones(
    session: Session, organization_id: UUID, contact_ids: Iterable[UUID]
) -> dict[UUID, str]:
    ids = set(contact_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(ContactPhoneNumber.contact_id, ContactPhoneNumber.e164).where(
            ContactPhoneNumber.organization_id == organization_id,
            ContactPhoneNumber.contact_id.in_(ids),
            ContactPhoneNumber.is_primary.is_(True),
        )
    ).all()
    return {row[0]: row[1] for row in rows}


def summaries(
    session: Session, organization_id: UUID, contacts: Sequence[Contact]
) -> list[ContactSummary]:
    ids = [contact.id for contact in contacts]
    tags = tags_by_contact(session, organization_id, ids)
    phones = primary_phones(session, organization_id, ids)
    return [
        ContactSummary(
            id=contact.id,
            display_name=contact.display_name,
            email=contact.email,
            status=contact.status,
            source=contact.source,
            primary_phone=phones.get(contact.id),
            tags=tags.get(contact.id, []),
            created_at=contact.created_at,
            updated_at=contact.updated_at,
        )
        for contact in contacts
    ]


def filtered_contacts(organization_id: UUID, filters: ContactFilter) -> Select[Contact]:
    """The contacts matching a filter (used by the list and by exports). Merged contacts are
    left out unless asked for by status."""
    query = select(Contact).where(Contact.organization_id == organization_id)
    if filters.status is not None:
        query = query.where(Contact.status == filters.status)
    else:
        query = query.where(Contact.status != ContactStatus.MERGED)
    if filters.tag_id is not None:
        query = query.where(
            select(ContactTag.contact_id)
            .where(
                ContactTag.organization_id == organization_id,
                ContactTag.contact_id == Contact.id,
                ContactTag.tag_id == filters.tag_id,
            )
            .exists()
        )
    if filters.q:
        term = filters.q
        digits = "".join(ch for ch in term if ch.isdigit())
        if not term.startswith("+"):
            # "0333 111" is how people type a national number; stored numbers carry the country
            # code instead of the leading zeros, so match the digits after them.
            digits = digits.lstrip("0")
        conditions: list[ColumnElement[bool]] = [
            Contact.display_name.ilike(_like(term)),
            Contact.email.ilike(_like(term)),
        ]
        if set(term) <= _PHONE_QUERY_CHARS and len(digits) >= _MIN_PHONE_QUERY_DIGITS:
            conditions.append(
                select(ContactPhoneNumber.id)
                .where(
                    ContactPhoneNumber.organization_id == organization_id,
                    ContactPhoneNumber.contact_id == Contact.id,
                    ContactPhoneNumber.e164.like(_like(digits)),
                )
                .exists()
            )
        query = query.where(or_(*conditions))
    return query


@dataclass(frozen=True, slots=True)
class FieldDefinitions:
    by_key: dict[str, CustomFieldDefinition]

    @classmethod
    def load(
        cls, session: Session, organization_id: UUID, *, active_only: bool = True
    ) -> FieldDefinitions:
        query = select(CustomFieldDefinition).where(
            CustomFieldDefinition.organization_id == organization_id
        )
        if active_only:
            query = query.where(CustomFieldDefinition.archived_at.is_(None))
        return cls({definition.key: definition for definition in session.scalars(query)})


class ContactService:
    """Every method acts inside one organization (the caller's ``OrgAccess``) and commits."""

    def __init__(self, session: Session, organization_id: UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    # --- reading ---------------------------------------------------------------------------

    def _contact(self, contact_id: UUID, *, for_update: bool = False) -> Contact:
        query = select(Contact).where(
            Contact.organization_id == self.organization_id, Contact.id == contact_id
        )
        if for_update:
            query = query.with_for_update()
        contact = self.session.scalars(query).one_or_none()
        if contact is None:
            raise ContactNotFoundError
        return contact

    def _editable(self, contact_id: UUID) -> Contact:
        contact = self._contact(contact_id, for_update=True)
        if contact.status is ContactStatus.MERGED:
            raise ContactNotEditableError(details={"merged_into_id": str(contact.merged_into_id)})
        return contact

    def list_contacts(self, filters: ContactFilter, page: PageParams) -> Page[ContactSummary]:
        """Newest first. The cursor is the last contact's id (UUIDv7, so time-ordered)."""
        query = filtered_contacts(self.organization_id, filters)
        if page.after is not None:
            query = query.where(Contact.id < page.after)
        rows = list(self.session.scalars(query.order_by(Contact.id.desc()).limit(page.limit + 1)))
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        return Page(
            items=summaries(self.session, self.organization_id, rows),
            next_cursor=rows[-1].id if has_more and rows else None,
        )

    def get_contact(self, contact_id: UUID) -> ContactRead:
        return self.read(self._contact(contact_id))

    def read(self, contact: Contact) -> ContactRead:
        org = self.organization_id
        phones = self.session.scalars(
            select(ContactPhoneNumber)
            .where(
                ContactPhoneNumber.organization_id == org,
                ContactPhoneNumber.contact_id == contact.id,
            )
            .order_by(ContactPhoneNumber.is_primary.desc(), ContactPhoneNumber.id)
        ).all()
        identities = self.session.scalars(
            select(ContactChannelIdentity)
            .where(
                ContactChannelIdentity.organization_id == org,
                ContactChannelIdentity.contact_id == contact.id,
            )
            .order_by(ContactChannelIdentity.id)
        ).all()
        values = self.session.execute(
            select(CustomFieldDefinition.key, ContactCustomFieldValue.value)
            .join(
                CustomFieldDefinition,
                (CustomFieldDefinition.id == ContactCustomFieldValue.definition_id)
                & (
                    CustomFieldDefinition.organization_id == ContactCustomFieldValue.organization_id
                ),
            )
            .where(
                ContactCustomFieldValue.organization_id == org,
                ContactCustomFieldValue.contact_id == contact.id,
                CustomFieldDefinition.archived_at.is_(None),
            )
        ).all()
        (summary,) = summaries(self.session, org, [contact])
        return ContactRead(
            **summary.model_dump(),
            merged_into_id=contact.merged_into_id,
            merged_at=contact.merged_at,
            phones=[PhoneRead.model_validate(phone) for phone in phones],
            identities=[IdentityRead.model_validate(identity) for identity in identities],
            custom_fields={row[0]: row[1] for row in values},
        )

    # --- creating and changing contacts ----------------------------------------------------

    def create_contact(self, body: ContactCreate, *, actor: AuditActor) -> ContactRead:
        contact = Contact(
            organization_id=self.organization_id,
            display_name=body.display_name,
            email=body.email,
            source=ContactSource.MANUAL,
        )
        self.session.add(contact)
        self.session.flush()
        primary_requested = any(phone.is_primary for phone in body.phones)
        for index, phone in enumerate(body.phones):
            make_primary = phone.is_primary if primary_requested else index == 0
            self._add_phone(contact, phone, primary=make_primary)
        self._set_tags(contact.id, body.tag_ids)
        self._set_values(contact.id, dict(body.custom_fields))
        record_audit(
            self.session,
            actor=actor,
            action="contacts.created",
            organization_id=self.organization_id,
            entity_type="contact",
            entity_id=contact.id,
            summary={"phones": len(body.phones), "tags": len(body.tag_ids)},
        )
        self.session.commit()
        return self.read(contact)

    def update_contact(
        self, contact_id: UUID, body: ContactUpdate, *, actor: AuditActor
    ) -> ContactRead:
        contact = self._editable(contact_id)
        changed: list[str] = []
        for name in ("display_name", "email", "status"):
            if name in body.model_fields_set:
                value = getattr(body, name)
                if name == "status" and value is None:
                    continue
                if getattr(contact, name) != value:
                    setattr(contact, name, value)
                    changed.append(name)
        if changed:
            record_audit(
                self.session,
                actor=actor,
                action="contacts.updated",
                organization_id=self.organization_id,
                entity_type="contact",
                entity_id=contact.id,
                summary={"fields": changed},
            )
        self.session.commit()
        return self.read(contact)

    # --- phones ----------------------------------------------------------------------------

    def _phone(self, contact_id: UUID, phone_id: UUID) -> ContactPhoneNumber:
        phone = self.session.scalars(
            select(ContactPhoneNumber)
            .where(
                ContactPhoneNumber.organization_id == self.organization_id,
                ContactPhoneNumber.contact_id == contact_id,
                ContactPhoneNumber.id == phone_id,
            )
            .with_for_update()
        ).one_or_none()
        if phone is None:
            raise PhoneNumberNotFoundError
        return phone

    def _has_primary(self, contact_id: UUID) -> bool:
        return (
            self.session.scalar(
                select(ContactPhoneNumber.id).where(
                    ContactPhoneNumber.organization_id == self.organization_id,
                    ContactPhoneNumber.contact_id == contact_id,
                    ContactPhoneNumber.is_primary.is_(True),
                )
            )
            is not None
        )

    def _clear_primary(self, contact_id: UUID) -> None:
        self.session.execute(
            update(ContactPhoneNumber)
            .where(
                ContactPhoneNumber.organization_id == self.organization_id,
                ContactPhoneNumber.contact_id == contact_id,
                ContactPhoneNumber.is_primary.is_(True),
            )
            .values(is_primary=False)
        )

    def _add_phone(
        self, contact: Contact, body: PhoneCreate, *, primary: bool
    ) -> ContactPhoneNumber:
        normalized = normalize_phone(body.number, body.default_country)
        if isinstance(normalized, PhoneProblem):
            raise InvalidPhoneNumberError(details={"reason": normalized.code})
        owner = owner_of_number(self.session, self.organization_id, normalized)
        if owner is not None and owner != contact.id:
            raise PhoneNumberInUseError(details={"contact_id": str(owner)})
        if owner == contact.id:
            existing = self.session.scalar(
                select(ContactPhoneNumber).where(
                    ContactPhoneNumber.organization_id == self.organization_id,
                    ContactPhoneNumber.e164 == normalized,
                )
            )
            if existing is not None:
                return existing  # already on this contact: adding it again changes nothing
        make_primary = primary or not self._has_primary(contact.id)
        if make_primary:
            self._clear_primary(contact.id)
        now = utcnow()
        phone = ContactPhoneNumber(
            organization_id=self.organization_id,
            contact_id=contact.id,
            e164=normalized,
            label=body.label,
            is_primary=make_primary,
            opt_in_status=body.opt_in_status,
            opt_in_changed_at=now if body.opt_in_status is not OptInStatus.UNKNOWN else None,
        )
        try:
            with self.session.begin_nested():
                self.session.add(phone)
        except IntegrityError as exc:  # another request added the same number just now
            winner = owner_of_number(self.session, self.organization_id, normalized)
            raise PhoneNumberInUseError(details={"contact_id": str(winner)}) from exc
        return phone

    def add_phone(self, contact_id: UUID, body: PhoneCreate, *, actor: AuditActor) -> ContactRead:
        contact = self._editable(contact_id)
        phone = self._add_phone(contact, body, primary=body.is_primary)
        record_audit(
            self.session,
            actor=actor,
            action="contacts.phone_added",
            organization_id=self.organization_id,
            entity_type="contact",
            entity_id=contact.id,
            summary={"phone_id": str(phone.id)},
        )
        self.session.commit()
        return self.read(contact)

    def update_phone(
        self, contact_id: UUID, phone_id: UUID, body: PhoneUpdate, *, actor: AuditActor
    ) -> ContactRead:
        contact = self._editable(contact_id)
        phone = self._phone(contact_id, phone_id)
        changed: dict[str, object] = {}
        fields = body.model_fields_set
        if "label" in fields and phone.label != body.label:
            phone.label = body.label
            changed["label"] = True
        if body.is_primary and not phone.is_primary:
            self._clear_primary(contact_id)
            self.session.flush()
            phone.is_primary = True
            changed["is_primary"] = True
        if body.opt_in_status is not None and body.opt_in_status != phone.opt_in_status:
            changed["opt_in_status"] = [phone.opt_in_status.value, body.opt_in_status.value]
            phone.opt_in_status = body.opt_in_status
            phone.opt_in_changed_at = utcnow()
        if body.suppressed is True and phone.suppressed_at is None:
            phone.suppressed_at = utcnow()
            phone.suppression_reason = body.suppression_reason
            changed["suppressed"] = True
        elif body.suppressed is False and phone.suppressed_at is not None:
            phone.suppressed_at = None
            phone.suppression_reason = None
            changed["suppressed"] = False
        if changed:
            record_audit(
                self.session,
                actor=actor,
                action="contacts.phone_updated",
                organization_id=self.organization_id,
                entity_type="contact",
                entity_id=contact.id,
                summary={"phone_id": str(phone.id), **changed},
            )
        self.session.commit()
        return self.read(contact)

    def remove_phone(self, contact_id: UUID, phone_id: UUID, *, actor: AuditActor) -> ContactRead:
        contact = self._editable(contact_id)
        phone = self._phone(contact_id, phone_id)
        was_primary = phone.is_primary
        self.session.delete(phone)
        self.session.flush()
        if was_primary:
            successor = self.session.scalars(
                select(ContactPhoneNumber)
                .where(
                    ContactPhoneNumber.organization_id == self.organization_id,
                    ContactPhoneNumber.contact_id == contact_id,
                )
                .order_by(ContactPhoneNumber.id)
                .limit(1)
            ).first()
            if successor is not None:
                successor.is_primary = True
        record_audit(
            self.session,
            actor=actor,
            action="contacts.phone_removed",
            organization_id=self.organization_id,
            entity_type="contact",
            entity_id=contact.id,
            summary={"phone_id": str(phone_id)},
        )
        self.session.commit()
        return self.read(contact)

    # --- tags on a contact -----------------------------------------------------------------

    def _set_tags(self, contact_id: UUID, tag_ids: Sequence[UUID]) -> None:
        wanted = set(tag_ids)
        if wanted:
            found = set(
                self.session.scalars(
                    select(Tag.id).where(
                        Tag.organization_id == self.organization_id, Tag.id.in_(wanted)
                    )
                )
            )
            missing = wanted - found
            if missing:
                raise TagNotFoundError(details={"tag_ids": sorted(str(tag) for tag in missing)})
        self.session.execute(
            delete(ContactTag).where(
                ContactTag.organization_id == self.organization_id,
                ContactTag.contact_id == contact_id,
                *([ContactTag.tag_id.not_in(wanted)] if wanted else []),
            )
        )
        add_tags(self.session, self.organization_id, contact_id, wanted)

    def set_tags(self, contact_id: UUID, tag_ids: Sequence[UUID]) -> ContactRead:
        contact = self._editable(contact_id)
        self._set_tags(contact_id, tag_ids)
        self.session.commit()
        return self.read(contact)

    # --- custom field values ---------------------------------------------------------------

    def _set_values(self, contact_id: UUID, values: dict[str, str | None]) -> None:
        if not values:
            return
        definitions = FieldDefinitions.load(self.session, self.organization_id).by_key
        unknown = sorted(key for key in values if key not in definitions)
        if unknown:
            raise CustomFieldNotFoundError(details={"keys": unknown})
        for key, raw in values.items():
            definition = definitions[key]
            if raw is None or not raw.strip():
                self.session.execute(
                    delete(ContactCustomFieldValue).where(
                        ContactCustomFieldValue.organization_id == self.organization_id,
                        ContactCustomFieldValue.contact_id == contact_id,
                        ContactCustomFieldValue.definition_id == definition.id,
                    )
                )
                continue
            value = normalize_field_value(definition.field_type, raw)
            if value is None:
                raise InvalidCustomFieldValueError(
                    details={"key": key, "field_type": definition.field_type.value}
                )
            set_field_value(self.session, self.organization_id, contact_id, definition.id, value)

    def set_custom_values(self, contact_id: UUID, values: dict[str, str | None]) -> ContactRead:
        contact = self._editable(contact_id)
        self._set_values(contact_id, values)
        self.session.commit()
        return self.read(contact)

    # --- the tag catalogue -----------------------------------------------------------------

    def list_tags(self) -> list[TagRead]:
        tags = self.session.scalars(
            select(Tag)
            .where(Tag.organization_id == self.organization_id)
            .order_by(func.lower(Tag.name))
        )
        return [TagRead.model_validate(tag) for tag in tags]

    def _tag(self, tag_id: UUID) -> Tag:
        tag = self.session.scalars(
            select(Tag).where(Tag.organization_id == self.organization_id, Tag.id == tag_id)
        ).one_or_none()
        if tag is None:
            raise TagNotFoundError
        return tag

    def create_tag(self, body: TagCreate, *, actor: AuditActor) -> TagRead:
        tag = Tag(organization_id=self.organization_id, name=body.name, color=body.color)
        try:
            with self.session.begin_nested():
                self.session.add(tag)
        except IntegrityError as exc:
            raise TagNameTakenError from exc
        record_audit(
            self.session,
            actor=actor,
            action="contacts.tag_created",
            organization_id=self.organization_id,
            entity_type="tag",
            entity_id=tag.id,
            summary={"name": tag.name},
        )
        self.session.commit()
        return TagRead.model_validate(tag)

    def update_tag(self, tag_id: UUID, body: TagUpdate, *, actor: AuditActor) -> TagRead:
        tag = self._tag(tag_id)
        if "name" in body.model_fields_set and body.name is not None:
            tag.name = body.name
        if "color" in body.model_fields_set:
            tag.color = body.color
        try:
            with self.session.begin_nested():
                self.session.flush()
        except IntegrityError as exc:
            raise TagNameTakenError from exc
        record_audit(
            self.session,
            actor=actor,
            action="contacts.tag_updated",
            organization_id=self.organization_id,
            entity_type="tag",
            entity_id=tag.id,
            summary={"name": tag.name},
        )
        self.session.commit()
        return TagRead.model_validate(tag)

    def delete_tag(self, tag_id: UUID, *, actor: AuditActor) -> None:
        tag = self._tag(tag_id)
        self.session.delete(tag)  # contact_tags rows go with it (ON DELETE CASCADE)
        record_audit(
            self.session,
            actor=actor,
            action="contacts.tag_deleted",
            organization_id=self.organization_id,
            entity_type="tag",
            entity_id=tag_id,
            summary={"name": tag.name},
        )
        self.session.commit()

    # --- custom field definitions ----------------------------------------------------------

    def list_fields(self, *, include_archived: bool = False) -> list[CustomFieldRead]:
        query = select(CustomFieldDefinition).where(
            CustomFieldDefinition.organization_id == self.organization_id
        )
        if not include_archived:
            query = query.where(CustomFieldDefinition.archived_at.is_(None))
        return [
            CustomFieldRead.model_validate(row)
            for row in self.session.scalars(query.order_by(CustomFieldDefinition.id))
        ]

    def create_field(self, body: CustomFieldCreate, *, actor: AuditActor) -> CustomFieldRead:
        definition = CustomFieldDefinition(
            organization_id=self.organization_id,
            key=body.key,
            label=body.label,
            field_type=body.field_type,
        )
        try:
            with self.session.begin_nested():
                self.session.add(definition)
        except IntegrityError as exc:
            raise CustomFieldKeyTakenError from exc
        record_audit(
            self.session,
            actor=actor,
            action="contacts.field_created",
            organization_id=self.organization_id,
            entity_type="custom_field",
            entity_id=definition.id,
            summary={"key": body.key, "field_type": body.field_type.value},
        )
        self.session.commit()
        return CustomFieldRead.model_validate(definition)

    def update_field(
        self, field_id: UUID, body: CustomFieldUpdate, *, actor: AuditActor
    ) -> CustomFieldRead:
        definition = self.session.scalars(
            select(CustomFieldDefinition).where(
                CustomFieldDefinition.organization_id == self.organization_id,
                CustomFieldDefinition.id == field_id,
            )
        ).one_or_none()
        if definition is None:
            raise CustomFieldNotFoundError
        if body.label is not None:
            definition.label = body.label
        if body.archived is True and definition.archived_at is None:
            definition.archived_at = utcnow()
        elif body.archived is False:
            definition.archived_at = None
        record_audit(
            self.session,
            actor=actor,
            action="contacts.field_updated",
            organization_id=self.organization_id,
            entity_type="custom_field",
            entity_id=definition.id,
            summary={"key": definition.key, "archived": definition.archived_at is not None},
        )
        self.session.commit()
        return CustomFieldRead.model_validate(definition)


# --- small writes shared with import and merge ------------------------------------------------


def add_tags(
    session: Session, organization_id: UUID, contact_id: UUID, tag_ids: Iterable[UUID]
) -> int:
    """Attach tags that are not attached yet; returns how many were added."""
    ids = list(set(tag_ids))
    if not ids:
        return 0
    result = session.execute(
        insert(ContactTag)
        .values(
            [
                {"organization_id": organization_id, "contact_id": contact_id, "tag_id": tag_id}
                for tag_id in ids
            ]
        )
        .on_conflict_do_nothing(index_elements=["contact_id", "tag_id"])
        .returning(ContactTag.tag_id)
    )
    return len(result.all())


def set_field_value(
    session: Session, organization_id: UUID, contact_id: UUID, definition_id: UUID, value: str
) -> bool:
    """Insert or replace one value; returns True if anything changed."""
    statement = insert(ContactCustomFieldValue).values(
        organization_id=organization_id,
        contact_id=contact_id,
        definition_id=definition_id,
        value=value,
    )
    result = session.execute(
        statement.on_conflict_do_update(
            index_elements=["contact_id", "definition_id"],
            set_={"value": statement.excluded.value, "updated_at": func.now()},
            where=ContactCustomFieldValue.value != statement.excluded.value,
        ).returning(ContactCustomFieldValue.contact_id)
    )
    return result.first() is not None
