"""Writing what Meta tells us: customer messages, Coexistence echoes, and delivery statuses.

Every function here is called by the webhook worker inside one transaction, with the tenant
already bound. Each is idempotent: Meta re-delivers webhooks, so the same event may arrive
several times, in any order. The unique keys (``wamid``, status ``dedup_key``) are the guard.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.time import utcnow
from app.infrastructure import outbox
from app.modules.contacts import ContactSource, IdentityRef, resolve_whatsapp_identity
from app.modules.identity import Permission, active_member_role, permissions_for
from app.modules.messaging.events import MESSAGE_RECEIVED
from app.modules.messaging.exceptions import StatusTargetNotFoundError
from app.modules.messaging.history import record_event
from app.modules.messaging.live import (
    CONVERSATION_MESSAGE,
    CONVERSATION_UPDATED,
    queue_conversation_hint,
)
from app.modules.messaging.media import register_received_media
from app.modules.messaging.models import (
    Conversation,
    ConversationEventType,
    ConversationStatus,
    Message,
    MessageDirection,
    MessageSource,
    MessageStatusEvent,
    ProcessingState,
    ProviderStatus,
)
from app.modules.teams import default_team_id, is_team_member

logger = get_logger(__name__)

CUSTOMER_SERVICE_WINDOW = timedelta(hours=24)

# Provider statuses only move forward. FAILED is handled separately.
_STATUS_RANK = {ProviderStatus.SENT: 1, ProviderStatus.DELIVERED: 2, ProviderStatus.READ: 3}
# A status from Meta proves the message left: no automatic or human resend may follow.
_SEND_HAPPENED_STATES = frozenset(
    {
        ProcessingState.QUEUED,
        ProcessingState.SENDING,
        ProcessingState.RETRY_WAIT,
        ProcessingState.UNKNOWN_OUTCOME,
    }
)


@dataclass(frozen=True, slots=True)
class IncomingMessage:
    """What the webhook worker hands over (built from the normalizer's output)."""

    wamid: str
    wa_id: str | None
    bsuid: str | None
    profile_name: str | None
    occurred_at: datetime
    message_type: str
    content: dict[str, Any]
    preview: str
    reply_to_wamid: str | None = None
    from_history: bool = False


@dataclass(frozen=True, slots=True)
class IncomingStatus:
    wamid: str
    status: str
    occurred_at: datetime
    callback_data: str | None
    errors: list[dict[str, Any]] | None


def get_or_create_conversation(
    session: Session, organization_id: UUID, phone_number_id: UUID, identity: IdentityRef
) -> Conversation:
    """One conversation per (sender number, customer identity), created race-safely and
    returned LOCKED (``FOR UPDATE``): the caller updates its counters next.

    A new conversation goes to the organization's default team (Phase 6 routing). Without
    an active default team it has no team, and only admins see it until one is set.
    """
    created_id = session.execute(
        insert(Conversation)
        .values(
            organization_id=organization_id,
            phone_number_id=phone_number_id,
            identity_id=identity.id,
            contact_id=identity.contact_id,
            status=ConversationStatus.OPEN,
            team_id=default_team_id(session, organization_id),
        )
        .on_conflict_do_nothing(
            index_elements=["organization_id", "phone_number_id", "identity_id"]
        )
        .returning(Conversation.id)
    ).scalar_one_or_none()
    conversation = session.scalars(
        select(Conversation)
        .where(
            Conversation.organization_id == organization_id,
            Conversation.phone_number_id == phone_number_id,
            Conversation.identity_id == identity.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if created_id is not None:
        record_event(
            session,
            conversation,
            ConversationEventType.CREATED,
            actor_user_id=None,
            to_value=conversation.team_id,
            reason="routed_to_default_team" if conversation.team_id else "no_default_team",
        )
        queue_conversation_hint(session, conversation, CONVERSATION_UPDATED)
    return conversation


def _reopen(session: Session, conversation: Conversation) -> None:
    """A customer wrote: the conversation needs attention again."""
    previous = conversation.status
    if previous is ConversationStatus.RESOLVED:
        conversation.status = ConversationStatus.OPEN
        conversation.resolved_at = None
        record_event(
            session,
            conversation,
            ConversationEventType.REOPENED,
            actor_user_id=None,
            from_value=previous,
            to_value=ConversationStatus.OPEN,
            reason="customer_replied",
        )
    elif previous is ConversationStatus.PENDING:
        conversation.status = ConversationStatus.OPEN
        record_event(
            session,
            conversation,
            ConversationEventType.STATUS_CHANGED,
            actor_user_id=None,
            from_value=previous,
            to_value=ConversationStatus.OPEN,
            reason="customer_replied",
        )
    assignee = conversation.assignee_user_id
    if assignee is not None and not _can_still_handle(session, conversation, assignee):
        # The assignee left (or was moved out of the team): back to the team's queue.
        conversation.assignee_user_id = None
        conversation.assigned_at = None
        record_event(
            session,
            conversation,
            ConversationEventType.UNASSIGNED,
            actor_user_id=None,
            from_value=assignee,
            reason="assignee_no_longer_available",
        )


def _can_still_handle(session: Session, conversation: Conversation, user_id: UUID) -> bool:
    role = active_member_role(session, conversation.organization_id, user_id)
    if role is None:
        return False
    permissions = permissions_for(role)
    if Permission.INBOX_SUPERVISE in permissions:
        return True
    if Permission.INBOX_HANDLE not in permissions or conversation.team_id is None:
        return False
    return is_team_member(session, conversation.organization_id, conversation.team_id, user_id)


def _insert_message(session: Session, values: dict[str, Any]) -> UUID | None:
    """Insert unless Meta's ``wamid`` is already stored. Returns the new ID, or None."""
    return session.execute(
        insert(Message)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["wamid"], index_where=Message.wamid.isnot(None))
        .returning(Message.id)
    ).scalar_one_or_none()


def _touch_last_message(conversation: Conversation, at: datetime, preview: str) -> None:
    if conversation.last_message_at is None or at >= conversation.last_message_at:
        conversation.last_message_at = at
        conversation.last_message_preview = preview[:200]


def record_inbound(
    session: Session, organization_id: UUID, phone_number_id: UUID, message: IncomingMessage
) -> UUID | None:
    """Store a customer message. Returns its ID, or None if it was a duplicate."""
    identity = resolve_whatsapp_identity(
        session,
        organization_id,
        wa_id=message.wa_id,
        bsuid=message.bsuid,
        profile_name=message.profile_name,
    )
    conversation = get_or_create_conversation(session, organization_id, phone_number_id, identity)
    message_id = _insert_message(
        session,
        {
            "organization_id": organization_id,
            "conversation_id": conversation.id,
            "phone_number_id": phone_number_id,
            "direction": MessageDirection.INBOUND,
            "source": MessageSource.HISTORY_SYNC
            if message.from_history
            else MessageSource.CUSTOMER,
            "message_type": message.message_type,
            "content": message.content,
            "wamid": message.wamid,
            "reply_to_wamid": message.reply_to_wamid,
            "occurred_at": message.occurred_at,
        },
    )
    if message_id is None:
        return None  # Meta re-delivered a message we already have

    register_received_media(
        session,
        organization_id,
        message_id=message_id,
        direction=MessageDirection.INBOUND,
        message_type=message.message_type,
        content=message.content,
    )
    _touch_last_message(conversation, message.occurred_at, message.preview)
    if not message.from_history:
        # Old imported messages never reopen a conversation or count as unread.
        # What automation rules ask about (Phase 7): the customer's first message here, and
        # whether this message reopens a resolved conversation.
        first_message = conversation.last_inbound_at is None
        reopened = conversation.status is ConversationStatus.RESOLVED
        if (
            conversation.last_inbound_at is None
            or message.occurred_at > conversation.last_inbound_at
        ):
            conversation.last_inbound_at = message.occurred_at
        window_end = message.occurred_at + CUSTOMER_SERVICE_WINDOW
        if conversation.window_expires_at is None or window_end > conversation.window_expires_at:
            conversation.window_expires_at = window_end
        previous_assignee = conversation.assignee_user_id
        _reopen(session, conversation)
        conversation.unread_count += 1
        outbox.add_event(
            session,
            event_type=MESSAGE_RECEIVED,
            aggregate_type="conversation",
            aggregate_id=conversation.id,
            organization_id=organization_id,
            payload={
                "conversation_id": str(conversation.id),
                "message_id": str(message_id),
                "first_message": first_message,
                "reopened": reopened,
            },
        )
        queue_conversation_hint(
            session,
            conversation,
            CONVERSATION_MESSAGE,
            previous_assignee_id=previous_assignee,
            was_unassigned=previous_assignee is None,
        )
    session.flush()
    return message_id


def record_echo(
    session: Session, organization_id: UUID, phone_number_id: UUID, message: IncomingMessage
) -> UUID | None:
    """Store a message the business sent outside our system (Coexistence: the WhatsApp
    Business App on the phone, or imported history). It is OUTBOUND but already sent, so it
    is recorded as accepted by Meta and the sender never touches it."""
    identity = resolve_whatsapp_identity(
        session,
        organization_id,
        wa_id=message.wa_id,
        bsuid=message.bsuid,
        profile_name=None,
        source=ContactSource.OUTBOUND,
    )
    conversation = get_or_create_conversation(session, organization_id, phone_number_id, identity)
    message_id = _insert_message(
        session,
        {
            "organization_id": organization_id,
            "conversation_id": conversation.id,
            "phone_number_id": phone_number_id,
            "direction": MessageDirection.OUTBOUND,
            "source": MessageSource.HISTORY_SYNC
            if message.from_history
            else MessageSource.WHATSAPP_BUSINESS_APP,
            "message_type": message.message_type,
            "content": message.content,
            "wamid": message.wamid,
            "occurred_at": message.occurred_at,
            "processing_state": ProcessingState.ACCEPTED_BY_META,
            "provider_status": ProviderStatus.SENT,
            "accepted_at": message.occurred_at,
            "sent_at": message.occurred_at,
        },
    )
    if message_id is None:
        return None
    # A file sent from the phone app is kept too: Meta's copy expires.
    register_received_media(
        session,
        organization_id,
        message_id=message_id,
        direction=MessageDirection.OUTBOUND,
        message_type=message.message_type,
        content=message.content,
    )
    _touch_last_message(conversation, message.occurred_at, message.preview)
    if conversation.last_outbound_at is None or message.occurred_at > conversation.last_outbound_at:
        conversation.last_outbound_at = message.occurred_at
    queue_conversation_hint(session, conversation, CONVERSATION_MESSAGE)
    session.flush()
    return message_id


def _find_status_target(
    session: Session, organization_id: UUID, status: IncomingStatus
) -> Message | None:
    message = session.scalars(
        select(Message)
        .where(Message.organization_id == organization_id, Message.wamid == status.wamid)
        .with_for_update()
    ).one_or_none()
    if message is not None or not status.callback_data:
        return message
    try:
        message_id = UUID(status.callback_data)  # we put our message ID there on every send
    except ValueError:
        return None
    return session.scalars(
        select(Message)
        .where(
            Message.organization_id == organization_id,
            Message.id == message_id,
            Message.direction == MessageDirection.OUTBOUND,
        )
        .with_for_update()
    ).one_or_none()


def apply_status(
    session: Session,
    organization_id: UUID,
    status: IncomingStatus,
    *,
    webhook_event_id: UUID | None = None,
) -> bool:
    """Apply a delivery status. Returns False for a duplicate. Raises
    ``StatusTargetNotFoundError`` (retryable) if the message is not stored yet."""
    message = _find_status_target(session, organization_id, status)
    if message is None:
        raise StatusTargetNotFoundError(details={"wamid": status.wamid})

    inserted = session.execute(
        insert(MessageStatusEvent)
        .values(
            organization_id=organization_id,
            message_id=message.id,
            status=status.status[:16],
            provider_timestamp=status.occurred_at,
            dedup_key=f"{status.wamid}:{status.status}:{int(status.occurred_at.timestamp())}"[:320],
            errors=status.errors,
            webhook_event_id=webhook_event_id,
        )
        .on_conflict_do_nothing(index_elements=["dedup_key"])
        .returning(MessageStatusEvent.id)
    ).scalar_one_or_none()
    if inserted is None:
        return False

    if message.processing_state in _SEND_HAPPENED_STATES:
        # The webhook proves Meta has the message, whatever our worker believed.
        message.processing_state = ProcessingState.ACCEPTED_BY_META
        message.accepted_at = message.accepted_at or utcnow()
        message.next_attempt_at = None
        message.last_error_code = None
    if message.wamid is None:
        message.wamid = status.wamid

    try:
        new = ProviderStatus(status.status)
    except ValueError:
        logger.info("messaging.status_ignored", status=status.status)
        _hint_message_changed(session, message)
        session.flush()
        return True

    current = message.provider_status
    if new is ProviderStatus.FAILED:
        if current is not ProviderStatus.READ:
            message.provider_status = ProviderStatus.FAILED
            message.failed_at = status.occurred_at
            first_error = (status.errors or [{}])[0]
            code = first_error.get("code")
            message.last_error_code = f"meta_{code}" if code is not None else "meta_failed"
            message.last_error_detail = {"errors": status.errors}
    elif current is None or (
        current is not ProviderStatus.FAILED and _STATUS_RANK[new] > _STATUS_RANK[current]
    ):
        message.provider_status = new
    timestamp_field = {
        ProviderStatus.SENT: "sent_at",
        ProviderStatus.DELIVERED: "delivered_at",
        ProviderStatus.READ: "read_at",
    }.get(new)
    if timestamp_field and getattr(message, timestamp_field) is None:
        setattr(message, timestamp_field, status.occurred_at)
    _hint_message_changed(session, message)
    session.flush()
    return True


def _hint_message_changed(session: Session, message: Message) -> None:
    conversation = session.get(Conversation, message.conversation_id)
    if conversation is not None:
        queue_conversation_hint(session, conversation, CONVERSATION_MESSAGE)
