"""Outbox event types published by the contacts module."""

from __future__ import annotations

IMPORT_QUEUED = "contacts.import_queued"  # routed to the ``bulk`` queue
EXPORT_REQUESTED = "contacts.export_requested"  # routed to the ``bulk`` queue
# A contact was folded into another. Messaging moves the merged contact's conversations.
CONTACTS_MERGED = "contacts.merged"
