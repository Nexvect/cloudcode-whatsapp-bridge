"""Messaging errors. Each carries a stable ``code``; ``details["reason"]`` narrows it down."""

from __future__ import annotations

from app.core.errors import (
    AuthenticationRequiredError,
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    PermissionDeniedError,
    TransientError,
    ValidationFailedError,
)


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


class MediaNotFoundError(NotFoundError):
    code = "MEDIA_NOT_FOUND"
    default_message = "File not found."


class MediaNotAcceptedError(ValidationFailedError):
    """The file's type is not allowed, or its content does not match the type it claims."""

    code = "MEDIA_NOT_ACCEPTED"
    default_message = "This file cannot be accepted."


class MediaTooLargeError(PayloadTooLargeError):
    code = "MEDIA_TOO_LARGE"
    default_message = "This file is larger than allowed for its type."


class MediaNotAvailableError(ConflictError):
    """Only a file whose stored copy is ready (``available``) can be downloaded or sent."""

    code = "MEDIA_NOT_AVAILABLE"
    default_message = "This file is not available."


class MediaAlreadyUsedError(ConflictError):
    code = "MEDIA_ALREADY_USED"
    default_message = "This file is already attached to another message. Upload it again."


class InboxActionNotAllowedError(PermissionDeniedError):
    """The caller can see the conversation but not do this to it (``details["reason"]``)."""

    code = "INBOX_ACTION_NOT_ALLOWED"
    default_message = "You cannot do this to this conversation."


class AssigneeNotEligibleError(ValidationFailedError):
    """The chosen person cannot take this conversation (``details["reason"]``)."""

    code = "ASSIGNEE_NOT_ELIGIBLE"
    default_message = "This person cannot be assigned this conversation."


class InboxTeamNotFoundError(NotFoundError):
    code = "TEAM_NOT_FOUND"
    default_message = "Team not found."


class StreamTicketInvalidError(AuthenticationRequiredError):
    code = "STREAM_TICKET_INVALID"
    default_message = "This stream ticket is unknown, used or expired. Ask for a new one."
