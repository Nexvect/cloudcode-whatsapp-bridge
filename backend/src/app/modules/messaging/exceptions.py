"""Messaging errors. Each carries a stable ``code``; ``details["reason"]`` narrows it down."""

from __future__ import annotations

from app.core.errors import ConflictError, NotFoundError, TransientError, ValidationFailedError


class ConversationNotFoundError(NotFoundError):
    code = "CONVERSATION_NOT_FOUND"
    default_message = "Conversation not found."


class MessageNotFoundError(NotFoundError):
    code = "MESSAGE_NOT_FOUND"
    default_message = "Message not found."


class MessageNotSendableError(ValidationFailedError):
    """The message cannot be sent as asked (closed window, bad template, bad recipient)."""

    code = "MESSAGE_NOT_SENDABLE"
    default_message = "This message cannot be sent."


class OutboundPausedError(ConflictError):
    code = "OUTBOUND_PAUSED"
    default_message = "Sending is paused for this organization. Try again later."


class CorrelationKeyConflictError(ConflictError):
    code = "IDEMPOTENCY_KEY_REUSED"
    default_message = "This Idempotency-Key was already used for a different message."


class MessageNotAwaitingDecisionError(ConflictError):
    code = "MESSAGE_NOT_AWAITING_DECISION"
    default_message = "Only a message whose sending outcome is unknown can be resolved."


class StatusTargetNotFoundError(TransientError):
    """A status webhook arrived before the send result was committed. Retry shortly."""

    code = "STATUS_TARGET_NOT_FOUND"
    default_message = "The message for this status is not stored yet."
