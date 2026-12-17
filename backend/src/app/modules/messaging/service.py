"""Inbox reads and the HTTP-facing send operations (spec sections 10 and 11).

Reads list conversations and messages newest first, with keyset cursors so new messages do
not shift pages. Sending is delegated to ``outbound``.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.db.tenancy import bind_tenant
from app.infrastructure.audit import AuditActor
from app.modules.contacts import IdentityRef, get_identities
from app.modules.messaging import media as media_files
from app.modules.messaging import outbound
from app.modules.messaging.exceptions import ConversationNotFoundError
from app.modules.messaging.models import (
    Conversation,
    ConversationStatus,
    Message,
    MessageMedia,
    MessageSource,
)
from app.modules.messaging.schemas import (
    ConversationRead,
    ConversationStart,
    CustomerRead,
    MediaMessageCreate,
    MediaRead,
    MessageCreate,
    MessageRead,
    TemplateMessageCreate,
    UnknownOutcomeResolve,
)
from app.modules.whatsapp_accounts import CredentialVault

_INTERNAL_CONTENT_KEYS = frozenset({"request_fingerprint"})


def _customer(ref: IdentityRef | None) -> CustomerRead | None:
    if ref is None:
        return None
    return CustomerRead(
        identity_id=ref.id,
        contact_id=ref.contact_id,
        identifier_type=ref.identifier_type,
        identifier_value=ref.identifier_value,
        profile_name=ref.profile_name,
    )


def conversation_read(
    conversation: Conversation,
    identity: IdentityRef | None,
    now: datetime,
    *,
    team_name: str | None = None,
    assignee_name: str | None = None,
) -> ConversationRead:
    return ConversationRead(
        id=conversation.id,
        phone_number_id=conversation.phone_number_id,
        contact_id=conversation.contact_id,
        customer=_customer(identity),
        status=conversation.status,
        automation_state=conversation.automation_state,
        automation_paused_at=conversation.automation_paused_at,
        team_id=conversation.team_id,
        team_name=team_name,
        assignee_user_id=conversation.assignee_user_id,
        assignee_name=assignee_name,
        assigned_at=conversation.assigned_at,
        last_inbound_at=conversation.last_inbound_at,
        last_outbound_at=conversation.last_outbound_at,
        last_message_at=conversation.last_message_at,
        last_message_preview=conversation.last_message_preview,
        unread_count=conversation.unread_count,
        window_expires_at=conversation.window_expires_at,
        window_open=conversation.window_expires_at is not None
        and conversation.window_expires_at > now,
    )


def media_read(media: MessageMedia) -> MediaRead:
    return MediaRead.model_validate(media)


def message_read(message: Message, media: MessageMedia | None = None) -> MessageRead:
    return MessageRead(
        id=message.id,
        conversation_id=message.conversation_id,
        direction=message.direction,
        source=message.source,
        message_type=message.message_type,
        content={k: v for k, v in message.content.items() if k not in _INTERNAL_CONTENT_KEYS},
        wamid=message.wamid,
        reply_to_wamid=message.reply_to_wamid,
        occurred_at=message.occurred_at,
        processing_state=message.processing_state,
        provider_status=message.provider_status,
        attempt_count=message.attempt_count,
        sent_at=message.sent_at,
        delivered_at=message.delivered_at,
        read_at=message.read_at,
        failed_at=message.failed_at,
        last_error_code=message.last_error_code,
        created_by_user_id=message.created_by_user_id,
        media=media_read(media) if media is not None else None,
    )


class MessagingService:
    def __init__(self, session: Session, settings: Settings, vault: CredentialVault) -> None:
        self.session = session
        self.settings = settings
        self.vault = vault

    # --- reads ---------------------------------------------------------------------------------

    def _conversation(self, organization_id: UUID, conversation_id: UUID) -> Conversation:
        conversation = self.session.scalars(
            select(Conversation).where(
                Conversation.organization_id == organization_id,
                Conversation.id == conversation_id,
            )
        ).one_or_none()
        if conversation is None:
            raise ConversationNotFoundError
        return conversation

    def list_conversations(
        self,
        organization_id: UUID,
        page: PageParams,
        *,
        status: ConversationStatus | None = None,
    ) -> Page[ConversationRead]:
        """Most recent activity first. The cursor is the last conversation's id."""
        activity = func.coalesce(Conversation.last_message_at, Conversation.created_at)
        query = select(Conversation).where(Conversation.organization_id == organization_id)
        if status is not None:
            query = query.where(Conversation.status == status)
        if page.after is not None:
            anchor = self.session.execute(
                select(activity, Conversation.id).where(
                    Conversation.organization_id == organization_id,
                    Conversation.id == page.after,
                )
            ).one_or_none()
            if anchor is not None:
                query = query.where(tuple_(activity, Conversation.id) < tuple_(*anchor))
        rows = list(
            self.session.scalars(
                query.order_by(activity.desc(), Conversation.id.desc()).limit(page.limit + 1)
            )
        )
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        identities = get_identities(
            self.session, organization_id, {row.identity_id for row in rows}
        )
        now = utcnow()
        return Page(
            items=[conversation_read(row, identities.get(row.identity_id), now) for row in rows],
            next_cursor=rows[-1].id if has_more and rows else None,
        )

    def get_conversation(self, organization_id: UUID, conversation_id: UUID) -> ConversationRead:
        conversation = self._conversation(organization_id, conversation_id)
        identities = get_identities(self.session, organization_id, {conversation.identity_id})
        return conversation_read(conversation, identities.get(conversation.identity_id), utcnow())

    def list_messages(
        self, organization_id: UUID, conversation_id: UUID, page: PageParams
    ) -> Page[MessageRead]:
        """Newest first (by when it happened). The cursor is the last message's id."""
        self._conversation(organization_id, conversation_id)
        query = select(Message).where(
            Message.organization_id == organization_id,
            Message.conversation_id == conversation_id,
        )
        if page.after is not None:
            anchor = self.session.execute(
                select(Message.occurred_at, Message.id).where(
                    Message.organization_id == organization_id,
                    Message.conversation_id == conversation_id,
                    Message.id == page.after,
                )
            ).one_or_none()
            if anchor is not None:
                query = query.where(tuple_(Message.occurred_at, Message.id) < tuple_(*anchor))
        rows = list(
            self.session.scalars(
                query.order_by(Message.occurred_at.desc(), Message.id.desc()).limit(page.limit + 1)
            )
        )
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        files = media_files.media_for_messages(
            self.session, organization_id, {row.id for row in rows}
        )
        return Page(
            items=[message_read(row, files.get(row.id)) for row in rows],
            next_cursor=rows[-1].id if has_more and rows else None,
        )

    # --- sending -------------------------------------------------------------------------------

    def send_in_conversation(
        self,
        organization_id: UUID,
        conversation_id: UUID,
        body: MessageCreate,
        *,
        user_id: UUID | None,
        idempotency_key: str | None,
    ) -> tuple[MessageRead, bool]:
        content: outbound.TextContent | outbound.TemplateContent | outbound.MediaContent
        if isinstance(body.message, MediaMessageCreate):
            content = outbound.MediaContent(
                media_id=body.message.media_id, caption=body.message.caption
            )
        elif isinstance(body.message, TemplateMessageCreate):
            content = outbound.TemplateContent(
                template_id=body.message.template_id,
                body_parameters=tuple(body.message.body_parameters),
            )
        else:
            content = outbound.TextContent(body=body.message.text)
        message, created = outbound.submit(
            self.session,
            self.settings,
            self.vault,
            outbound.OutboundCommand(
                organization_id=organization_id,
                conversation_id=conversation_id,
                content=content,
                source=MessageSource.INBOX_AGENT,
                correlation_key=idempotency_key,
                created_by_user_id=user_id,
            ),
        )
        attached = media_files.media_for_messages(self.session, organization_id, {message.id})
        return message_read(message, attached.get(message.id)), created

    def start_conversation(
        self,
        organization_id: UUID,
        body: ConversationStart,
        *,
        user_id: UUID | None,
        idempotency_key: str | None,
    ) -> tuple[MessageRead, bool]:
        message, created = outbound.submit(
            self.session,
            self.settings,
            self.vault,
            outbound.OutboundCommand(
                organization_id=organization_id,
                phone_number_id=body.phone_number_id,
                to=body.to,
                content=outbound.TemplateContent(
                    template_id=body.template_id, body_parameters=tuple(body.body_parameters)
                ),
                source=MessageSource.INBOX_AGENT,
                correlation_key=idempotency_key,
                created_by_user_id=user_id,
            ),
        )
        return message_read(message), created

    def resolve_unknown_outcome(
        self,
        organization_id: UUID,
        message_id: UUID,
        body: UnknownOutcomeResolve,
        *,
        actor: AuditActor,
    ) -> MessageRead:
        message = outbound.resolve_unknown_outcome(
            self.session,
            organization_id,
            message_id,
            action=outbound.ResolveAction(body.action),
            reason=body.reason,
            actor=actor,
        )
        return message_read(message)


def move_contact_conversations(
    session: Session, organization_id: UUID, *, from_contact_id: UUID, to_contact_id: UUID
) -> int:
    """After two contacts were merged: point the merged one's conversations at the kept one.

    Safe to run again (nothing left to move). Conversations are keyed by the sender number and
    the customer identity, and identities moved with the merge, so no two can collide.
    """
    bind_tenant(session, organization_id)
    result = session.execute(
        update(Conversation)
        .where(
            Conversation.organization_id == organization_id,
            Conversation.contact_id == from_contact_id,
        )
        .values(contact_id=to_contact_id)
    )
    session.commit()
    return int(getattr(result, "rowcount", 0) or 0)
