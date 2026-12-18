"""What rule actions do to a conversation, through the messaging module's public API.

Every function here only flushes: the engine commits the run, its actions and their effects
together.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ValidationFailedError
from app.modules import messaging
from app.modules.automation.definition import ReplyTemplateAction, ReplyTextAction
from app.modules.whatsapp_accounts import CredentialVault


class ActionNotPossibleError(ValidationFailedError):
    code = "AUTOMATION_ACTION_NOT_POSSIBLE"
    default_message = "This action could not be carried out."


def reply(
    session: Session,
    settings: Settings,
    vault: CredentialVault,
    organization_id: UUID,
    conversation_id: UUID,
    action: ReplyTextAction | ReplyTemplateAction,
    *,
    correlation_key: str,
) -> UUID:
    """Queue the reply. The outbound worker sends it, with every check a person's send gets
    (pauses, the 24-hour window, template approval)."""
    content: messaging.TextContent | messaging.TemplateContent
    if isinstance(action, ReplyTextAction):
        content = messaging.TextContent(body=action.text)
    else:
        content = messaging.TemplateContent(
            template_id=action.template_id, body_parameters=tuple(action.body_parameters)
        )
    message, _ = messaging.submit(
        session,
        settings,
        vault,
        messaging.OutboundCommand(
            organization_id=organization_id,
            content=content,
            source=messaging.MessageSource.AUTOMATION,
            conversation_id=conversation_id,
            correlation_key=correlation_key,
        ),
        commit=False,
    )
    return message.id


# --- the inbox (Phase 6): rules act as the system, never as a person ------------------------


def assign_team(
    session: Session, organization_id: UUID, conversation_id: UUID, team_id: UUID
) -> bool:
    return messaging.set_team_by_automation(session, organization_id, conversation_id, team_id)


def assign_user(
    session: Session, organization_id: UUID, conversation_id: UUID, user_id: UUID
) -> bool:
    return messaging.assign_by_automation(session, organization_id, conversation_id, user_id)


def add_note(session: Session, organization_id: UUID, conversation_id: UUID, text: str) -> UUID:
    return messaging.add_note_by_automation(session, organization_id, conversation_id, text)
