"""Messaging module (Phase 4): conversations, inbound and status recording, and sending.

Public API for other modules (the webhooks module records what Meta reports through it).
"""

from app.modules.messaging.events import MESSAGE_RECEIVED, OUTBOUND_QUEUED
from app.modules.messaging.exceptions import StatusTargetNotFoundError
from app.modules.messaging.inbound import (
    IncomingMessage,
    IncomingStatus,
    apply_status,
    record_echo,
    record_inbound,
)
from app.modules.messaging.models import MessageSource

__all__ = [
    "MESSAGE_RECEIVED",
    "OUTBOUND_QUEUED",
    "IncomingMessage",
    "IncomingStatus",
    "MessageSource",
    "StatusTargetNotFoundError",
    "apply_status",
    "record_echo",
    "record_inbound",
]
