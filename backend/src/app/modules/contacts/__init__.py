"""Contacts module: WhatsApp identities (Phase 4); phone numbers, tags, custom fields,
duplicate merging, CSV import and export (Phase 5).

Public API for other modules: resolve a WhatsApp sender to a contact identity, and the event
names other modules subscribe to.
"""

from app.modules.contacts.audience import (
    Audience,
    AudienceMember,
    active_custom_field_keys,
    audience_members,
    contact_names,
)
from app.modules.contacts.events import CONTACTS_MERGED, EXPORT_REQUESTED, IMPORT_QUEUED
from app.modules.contacts.models import ContactSource, IdentityType, OptInStatus
from app.modules.contacts.records import add_tags
from app.modules.contacts.service import (
    IdentityRef,
    contact_tag_ids,
    existing_tag_ids,
    get_identities,
    get_identity,
    normalize_wa_id,
    resolve_whatsapp_identity,
)

__all__ = [
    "CONTACTS_MERGED",
    "EXPORT_REQUESTED",
    "IMPORT_QUEUED",
    "Audience",
    "AudienceMember",
    "ContactSource",
    "IdentityRef",
    "IdentityType",
    "OptInStatus",
    "active_custom_field_keys",
    "add_tags",
    "audience_members",
    "contact_names",
    "contact_tag_ids",
    "existing_tag_ids",
    "get_identities",
    "get_identity",
    "normalize_wa_id",
    "resolve_whatsapp_identity",
]
