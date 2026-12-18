"""Messaging module (Phase 4): conversations, inbound and status recording, sending, and
files in messages (Phase 4b).

Public API for other modules (the webhooks module records what Meta reports through it).
"""

from app.modules.messaging.automation_support import (
    ConversationFacts,
    InboundFacts,
    add_note_by_automation,
    assign_by_automation,
    inbound_facts,
    is_answered_since,
    lock_conversation_facts,
    set_team_by_automation,
    unanswered_conversations,
)
from app.modules.messaging.bulk_support import IN_FLIGHT, Delivery, bulk_delivery_view
from app.modules.messaging.events import (
    CONVERSATION_ASSIGNED,
    MEDIA_DOWNLOAD_REQUESTED,
    MESSAGE_RECEIVED,
    OUTBOUND_QUEUED,
)
from app.modules.messaging.exceptions import (
    CorrelationKeyConflictError,
    MessageNotSendableError,
    OutboundPausedError,
    StatusTargetNotFoundError,
)
from app.modules.messaging.inbound import (
    IncomingMessage,
    IncomingStatus,
    apply_status,
    record_echo,
    record_inbound,
)
from app.modules.messaging.models import MessageSource
from app.modules.messaging.outbound import (
    OutboundCommand,
    TemplateContent,
    TextContent,
    submit,
)
from app.modules.messaging.pauses import pause_overview
from app.modules.messaging.reports import InboxReport, inbox_report, recent_outbound_outcomes

__all__ = [
    "CONVERSATION_ASSIGNED",
    "IN_FLIGHT",
    "MEDIA_DOWNLOAD_REQUESTED",
    "MESSAGE_RECEIVED",
    "OUTBOUND_QUEUED",
    "ConversationFacts",
    "CorrelationKeyConflictError",
    "Delivery",
    "InboundFacts",
    "InboxReport",
    "IncomingMessage",
    "IncomingStatus",
    "MessageNotSendableError",
    "MessageSource",
    "OutboundCommand",
    "OutboundPausedError",
    "StatusTargetNotFoundError",
    "TemplateContent",
    "TextContent",
    "add_note_by_automation",
    "apply_status",
    "assign_by_automation",
    "bulk_delivery_view",
    "inbound_facts",
    "inbox_report",
    "is_answered_since",
    "lock_conversation_facts",
    "pause_overview",
    "recent_outbound_outcomes",
    "record_echo",
    "record_inbound",
    "set_team_by_automation",
    "submit",
    "unanswered_conversations",
]
