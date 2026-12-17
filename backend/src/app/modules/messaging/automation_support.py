"""What the automation engine needs to know about conversations and messages (Phase 7).

Read-only views, so the automation module never touches messaging tables directly. Writes
(replies, assignment, notes) go through messaging's normal entry points.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.time import utcnow
from app.modules.messaging.exceptions import ConversationNotFoundError, InboxTeamNotFoundError
from app.modules.messaging.history import record_event
from app.modules.messaging.inbox import require_eligible_assignee
from app.modules.messaging.live import (
    CONVERSATION_NOTE,
    CONVERSATION_UPDATED,
    queue_conversation_hint,
)
from app.modules.messaging.models import (
    AutomationState,
    Conversation,
    ConversationEventType,
    ConversationNote,
    ConversationStatus,
    Message,
    MessageDirection,
    MessageSource,
    ProcessingState,
    ProviderStatus,
)
from app.modules.teams import active_team_ids

# An answer that is on its way or arrived. REJECTED/ABANDONED messages and messages Meta
# reports as FAILED never reached the customer, so they do not count as an answer.
_ANSWER_STATES = frozenset(
    {
        ProcessingState.QUEUED,
        ProcessingState.SENDING,
        ProcessingState.RETRY_WAIT,
        ProcessingState.UNKNOWN_OUTCOME,
        ProcessingState.ACCEPTED_BY_META,
    }
)


@dataclass(frozen=True, slots=True)
class ConversationFacts:
    id: UUID
    phone_number_id: UUID
    contact_id: UUID
    status: ConversationStatus
    automation_active: bool  # False while a person has taken the conversation over
    last_inbound_at: datetime | None


@dataclass(frozen=True, slots=True)
class InboundFacts:
    id: UUID
    conversation_id: UUID
    from_customer: bool  # never an echo, an import, or one of our own sends
    message_type: str
    text: str | None
    occurred_at: datetime


def _facts(conversation: Conversation) -> ConversationFacts:
    return ConversationFacts(
        id=conversation.id,
        phone_number_id=conversation.phone_number_id,
        contact_id=conversation.contact_id,
        status=conversation.status,
        automation_active=conversation.automation_state is AutomationState.ACTIVE,
        last_inbound_at=conversation.last_inbound_at,
    )


def lock_conversation_facts(
    session: Session, organization_id: UUID, conversation_id: UUID
) -> ConversationFacts | None:
    """Lock the conversation for the rest of the transaction (``FOR UPDATE``), so two rule
    runs for the same conversation happen one after the other, and return what rules read."""
    conversation = session.scalars(
        select(Conversation)
        .where(
            Conversation.organization_id == organization_id,
            Conversation.id == conversation_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    return _facts(conversation) if conversation is not None else None


def message_text(message_type: str, content: dict[str, Any]) -> str | None:
    """The words a customer typed or tapped: a text body, a caption, a button's label."""
    if message_type == "text":
        return str(content.get("body") or "") or None
    if message_type == "button":
        return str(content.get("text") or "") or None
    if message_type == "interactive":
        for key in ("button_reply", "list_reply"):
            reply = content.get(key)
            if isinstance(reply, dict) and reply.get("title"):
                return str(reply["title"])
        return None
    caption = content.get("caption")
    return str(caption) if caption else None


def inbound_facts(session: Session, organization_id: UUID, message_id: UUID) -> InboundFacts | None:
    message = session.scalars(
        select(Message).where(Message.organization_id == organization_id, Message.id == message_id)
    ).one_or_none()
    if message is None:
        return None
    return InboundFacts(
        id=message.id,
        conversation_id=message.conversation_id,
        from_customer=message.direction is MessageDirection.INBOUND
        and message.source is MessageSource.CUSTOMER,
        message_type=message.message_type,
        text=message_text(message.message_type, message.content),
        occurred_at=message.occurred_at,
    )


def _answered_since(organization_id: UUID, since: Any) -> Any:  # SQL expression
    return exists().where(
        Message.organization_id == organization_id,
        Message.conversation_id == Conversation.id,
        Message.direction == MessageDirection.OUTBOUND,
        Message.occurred_at >= since,
        Message.processing_state.in_(list(_ANSWER_STATES)),
        (Message.provider_status.is_(None)) | (Message.provider_status != ProviderStatus.FAILED),
    )


def is_answered_since(
    session: Session, organization_id: UUID, conversation_id: UUID, since: datetime
) -> bool:
    return bool(
        session.scalar(
            select(Conversation.id).where(
                Conversation.organization_id == organization_id,
                Conversation.id == conversation_id,
                _answered_since(organization_id, since),
            )
        )
    )


def unanswered_conversations(
    session: Session,
    organization_id: UUID,
    *,
    waiting_since_before: datetime,
    waiting_since_after: datetime,
    phone_number_ids: set[UUID] | None,
    limit: int,
) -> list[tuple[UUID, datetime]]:
    """Open conversations whose customer wrote last between the two times and has had no
    answer since. Returns ``(conversation_id, last_inbound_at)``, longest waiting first."""
    query = select(Conversation.id, Conversation.last_inbound_at).where(
        Conversation.organization_id == organization_id,
        Conversation.status != ConversationStatus.RESOLVED,
        Conversation.last_inbound_at.is_not(None),
        Conversation.last_inbound_at <= waiting_since_before,
        Conversation.last_inbound_at > waiting_since_after,
        ~_answered_since(organization_id, Conversation.last_inbound_at),
    )
    if phone_number_ids:
        query = query.where(Conversation.phone_number_id.in_(phone_number_ids))
    rows = session.execute(query.order_by(Conversation.last_inbound_at).limit(limit))
    return [(conversation_id, at) for conversation_id, at in rows if at is not None]


# --- changes made by a rule (no commit: the rule's run commits everything together) ----------

AUTOMATION_REASON = "automation_rule"


def _conversation(session: Session, organization_id: UUID, conversation_id: UUID) -> Conversation:
    conversation = session.scalars(
        select(Conversation)
        .where(Conversation.organization_id == organization_id, Conversation.id == conversation_id)
        .with_for_update()
    ).one_or_none()
    if conversation is None:
        raise ConversationNotFoundError
    return conversation


def set_team_by_automation(
    session: Session, organization_id: UUID, conversation_id: UUID, team_id: UUID
) -> bool:
    """Move the conversation to a team. Someone assigned who is not in that team is
    unassigned, as when a manager moves it. Returns False if it was already there."""
    conversation = _conversation(session, organization_id, conversation_id)
    if not active_team_ids(session, organization_id, [team_id]):
        raise InboxTeamNotFoundError
    previous_team = conversation.team_id
    if previous_team == team_id:
        return False
    previous_assignee = conversation.assignee_user_id
    conversation.team_id = team_id
    record_event(
        session,
        conversation,
        ConversationEventType.TEAM_CHANGED,
        actor_user_id=None,
        from_value=previous_team,
        to_value=team_id,
        reason=AUTOMATION_REASON,
    )
    if previous_assignee is not None:
        try:
            require_eligible_assignee(session, organization_id, team_id, previous_assignee)
        except AppError:
            conversation.assignee_user_id = None
            conversation.assigned_at = None
            record_event(
                session,
                conversation,
                ConversationEventType.UNASSIGNED,
                actor_user_id=None,
                from_value=previous_assignee,
                reason="not_in_new_team",
            )
    queue_conversation_hint(
        session,
        conversation,
        CONVERSATION_UPDATED,
        previous_team_id=previous_team,
        previous_assignee_id=previous_assignee,
        was_unassigned=previous_assignee is None,
    )
    session.flush()
    return True


def assign_by_automation(
    session: Session, organization_id: UUID, conversation_id: UUID, user_id: UUID
) -> bool:
    """Assign the conversation to a person who may handle it (same check as the inbox).
    Returns False if they already have it."""
    conversation = _conversation(session, organization_id, conversation_id)
    previous = conversation.assignee_user_id
    if previous == user_id:
        return False
    require_eligible_assignee(session, organization_id, conversation.team_id, user_id)
    conversation.assignee_user_id = user_id
    conversation.assigned_at = utcnow()
    record_event(
        session,
        conversation,
        ConversationEventType.ASSIGNED,
        actor_user_id=None,
        from_value=previous,
        to_value=user_id,
        reason=AUTOMATION_REASON,
    )
    queue_conversation_hint(
        session,
        conversation,
        CONVERSATION_UPDATED,
        previous_assignee_id=previous,
        was_unassigned=previous is None,
    )
    session.flush()
    return True


def add_note_by_automation(
    session: Session, organization_id: UUID, conversation_id: UUID, body: str
) -> UUID:
    """An internal note with no author (the app shows it as written by automation)."""
    conversation = _conversation(session, organization_id, conversation_id)
    note = ConversationNote(
        organization_id=organization_id,
        conversation_id=conversation.id,
        author_user_id=None,
        body=body,
    )
    session.add(note)
    queue_conversation_hint(session, conversation, CONVERSATION_NOTE)
    session.flush()
    return note.id
