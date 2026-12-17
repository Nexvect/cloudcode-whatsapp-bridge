"""Outbox event types published by the messaging module."""

from __future__ import annotations

MESSAGE_RECEIVED = "messaging.message_received"  # Phase 7 automation subscribes
OUTBOUND_QUEUED = "messaging.outbound_queued"  # routed to the ``outbound`` queue
