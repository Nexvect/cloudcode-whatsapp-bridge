"""Outbox event types published by the messaging module."""

from __future__ import annotations

MESSAGE_RECEIVED = "messaging.message_received"  # Phase 7 automation subscribes
OUTBOUND_QUEUED = "messaging.outbound_queued"  # routed to the ``outbound`` queue
MEDIA_DOWNLOAD_REQUESTED = "messaging.media_download_requested"  # routed to the ``media`` queue
# Someone (or an automation) assigned a conversation to a person other than themselves.
CONVERSATION_ASSIGNED = "messaging.conversation_assigned"  # Phase 9 notifications subscribe
