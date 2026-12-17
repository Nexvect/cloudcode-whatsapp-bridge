"""Contacts module (Phase 4 core; Phase 5 adds CSV import, tags, custom fields, merging).

Public API: resolve a WhatsApp sender to a contact identity.
"""

from app.modules.contacts.models import ContactSource, IdentityType
from app.modules.contacts.service import (
    IdentityRef,
    get_identities,
    get_identity,
    normalize_wa_id,
    resolve_whatsapp_identity,
)

__all__ = [
    "ContactSource",
    "IdentityRef",
    "IdentityType",
    "get_identities",
    "get_identity",
    "normalize_wa_id",
    "resolve_whatsapp_identity",
]
