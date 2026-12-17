"""Writing a conversation's handling history (``conversation_events``) and the automation pause.

Shared by the inbox (people acting), inbound recording (routing, reopening) and sending (a
person's reply pauses automation). Callers hold the conversation row locked and commit.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.modules.messaging.models import (
    AutomationState,
    Conversation,
    ConversationActorType,
    ConversationEvent,
    ConversationEventType,
)


def record_event(
    session: Session,
    conversation: Conversation,
    event_type: ConversationEventType,
    *,
    actor_user_id: UUID | None,
    from_value: object = None,
    to_value: object = None,
    reason: str | None = None,
) -> ConversationEvent:
    """Append one history row. ``actor_user_id`` None means the system did it."""
    event = ConversationEvent(
        organization_id=conversation.organization_id,
        conversation_id=conversation.id,
        event_type=event_type,
        actor_type=ConversationActorType.SYSTEM
        if actor_user_id is None
        else ConversationActorType.USER,
        actor_user_id=actor_user_id,
        from_value=None if from_value is None else str(from_value)[:64],
        to_value=None if to_value is None else str(to_value)[:64],
        reason=reason,
    )
    session.add(event)
    return event


def pause_automation(
    session: Session, conversation: Conversation, *, user_id: UUID | None, reason: str
) -> bool:
    """Hand the conversation to people: automations must not answer until someone resumes
    them. Returns False if it was already paused."""
    if conversation.automation_state is AutomationState.PAUSED_FOR_MANUAL:
        return False
    conversation.automation_state = AutomationState.PAUSED_FOR_MANUAL
    conversation.automation_paused_at = utcnow()
    conversation.automation_paused_by_user_id = user_id
    record_event(
        session,
        conversation,
        ConversationEventType.AUTOMATION_PAUSED,
        actor_user_id=user_id,
        from_value=AutomationState.ACTIVE,
        to_value=AutomationState.PAUSED_FOR_MANUAL,
        reason=reason,
    )
    return True


def resume_automation(session: Session, conversation: Conversation, *, user_id: UUID) -> bool:
    if conversation.automation_state is AutomationState.ACTIVE:
        return False
    conversation.automation_state = AutomationState.ACTIVE
    conversation.automation_paused_at = None
    conversation.automation_paused_by_user_id = None
    record_event(
        session,
        conversation,
        ConversationEventType.AUTOMATION_RESUMED,
        actor_user_id=user_id,
        from_value=AutomationState.PAUSED_FOR_MANUAL,
        to_value=AutomationState.ACTIVE,
    )
    return True
