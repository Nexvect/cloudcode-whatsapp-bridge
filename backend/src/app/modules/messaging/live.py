"""Real-time hints about conversations (published after commit, see ``infrastructure.realtime``).

Every hint about a conversation carries the conversation's ID as ``entity_id``; the browser
refetches that conversation (and its messages, notes or events) through the REST API.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.realtime import Hint, queue_hint
from app.modules.messaging.models import Conversation, Message

CONVERSATION_UPDATED = "conversation.updated"  # status, team, assignee, automation, unread
CONVERSATION_MESSAGE = "conversation.message"  # a message was added or its delivery changed
CONVERSATION_NOTE = "conversation.note"


def queue_conversation_hint(
    session: Session,
    conversation: Conversation,
    hint_type: str,
    *,
    previous_team_id: UUID | None = None,
    previous_assignee_id: UUID | None = None,
    was_unassigned: bool = False,
) -> None:
    """Tell everyone who can see the conversation now, or could see it before this change
    (pass the previous team and assignee), so a conversation that moves away disappears."""
    teams: Iterable[UUID | None] = (conversation.team_id, previous_team_id)
    users: Iterable[UUID | None] = (conversation.assignee_user_id, previous_assignee_id)
    queue_hint(
        session,
        Hint(
            organization_id=conversation.organization_id,
            type=hint_type,
            entity_id=conversation.id,
            team_ids=frozenset(team for team in teams if team is not None),
            user_ids=frozenset(user for user in users if user is not None),
            team_wide=was_unassigned or conversation.assignee_user_id is None,
        ),
    )


def queue_message_hint(session: Session, organization_id: UUID, message_id: UUID) -> None:
    """A message's sending state changed: tell whoever can see its conversation."""
    conversation = session.scalars(
        select(Conversation)
        .join(
            Message,
            (Message.conversation_id == Conversation.id)
            & (Message.organization_id == Conversation.organization_id),
        )
        .where(Message.organization_id == organization_id, Message.id == message_id)
    ).one_or_none()
    if conversation is not None:
        queue_conversation_hint(session, conversation, CONVERSATION_MESSAGE)
