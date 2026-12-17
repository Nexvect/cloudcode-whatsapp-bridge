"""Sending: validate and queue (``submit``), the worker's send (``deliver``), the sweeper,
and the human decision after an unknown outcome (``resolve_unknown_outcome``).

The one rule that shapes everything here: a message is sent to Meta AT MOST ONCE unless a
person decides otherwise (spec 10.6). So:

* ``deliver`` moves the message to SENDING and COMMITS before calling Meta. A second worker,
  a re-delivered task or the sweeper sees SENDING and does nothing.
* A lost answer (``MetaOutcomeUnknownError``), a crash, or any unexpected error ends in
  UNKNOWN_OUTCOME, which nothing retries automatically.
* Only an error that proves the request never reached Meta (connection refused, a Meta error
  response) may lead to another attempt.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure import outbox
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.meta import (
    MetaApiError,
    MetaGraphClient,
    MetaOutcomeUnknownError,
    MetaTransientError,
)
from app.infrastructure.rate_limit import TokenBucket
from app.infrastructure.storage import (
    ObjectNotFoundError,
    ObjectStorage,
    StorageUnavailableError,
    get_object_storage,
)
from app.modules.contacts import (
    ContactSource,
    IdentityType,
    get_identity,
    normalize_wa_id,
    resolve_whatsapp_identity,
)
from app.modules.messaging.events import OUTBOUND_QUEUED
from app.modules.messaging.exceptions import (
    ConversationNotFoundError,
    CorrelationKeyConflictError,
    MediaAlreadyUsedError,
    MediaNotAvailableError,
    MediaNotFoundError,
    MessageNotAwaitingDecisionError,
    MessageNotFoundError,
    MessageNotSendableError,
    OutboundPausedError,
)
from app.modules.messaging.history import pause_automation
from app.modules.messaging.inbound import get_or_create_conversation
from app.modules.messaging.live import (
    CONVERSATION_MESSAGE,
    queue_conversation_hint,
    queue_message_hint,
)
from app.modules.messaging.media import spooled_file
from app.modules.messaging.media_types import CAPTION_KINDS, SENDABLE_KINDS
from app.modules.messaging.models import (
    Conversation,
    MediaKind,
    MediaState,
    Message,
    MessageDirection,
    MessageMedia,
    MessageSource,
    ProcessingState,
)
from app.modules.messaging.pauses import PAUSED_NUMBER, active_pause_reason
from app.modules.organizations import OrganizationService, OrganizationStatus
from app.modules.whatsapp_accounts import (
    CredentialVault,
    Sender,
    SenderNotUsableError,
    TemplateNotUsableError,
    TemplateSpec,
    get_sendable_template,
    resolve_sender,
)

logger = get_logger(__name__)

_MAX_RETRY_DELAY_SECONDS = 300
_MEDIA_TYPES = frozenset(kind.value for kind in MediaKind)


# --- commands ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TextContent:
    body: str


@dataclass(frozen=True, slots=True)
class TemplateContent:
    template_id: UUID
    body_parameters: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MediaContent:
    """A file the organization uploaded earlier (``POST /media``), with an optional caption."""

    media_id: UUID
    caption: str | None = None


@dataclass(frozen=True, slots=True)
class OutboundCommand:
    """One message to send. Either ``conversation_id``, or ``phone_number_id`` + ``to``
    (an E.164 number) to start a conversation (templates only: the window is closed)."""

    organization_id: UUID
    content: TextContent | TemplateContent | MediaContent
    source: MessageSource
    conversation_id: UUID | None = None
    phone_number_id: UUID | None = None
    to: str | None = None
    correlation_key: str | None = None
    created_by_user_id: UUID | None = None


def _not_sendable(reason: str, **details: Any) -> MessageNotSendableError:
    return MessageNotSendableError(details={"reason": reason, **details})


def _content_document(
    content: TextContent | TemplateContent | MediaContent, spec: TemplateSpec | None
) -> dict[str, Any]:
    if isinstance(content, TextContent):
        return {"body": content.body}
    if isinstance(content, MediaContent):
        document: dict[str, Any] = {"media_id": str(content.media_id)}
        if content.caption:
            document["caption"] = content.caption
        return document
    assert spec is not None  # noqa: S101  # templates always come with their spec
    return {
        "template_id": str(content.template_id),
        "name": spec.name,
        "language": spec.language,
        "body_parameters": list(content.body_parameters),
    }


def _request_fingerprint(conversation_id: UUID, document: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"conversation_id": str(conversation_id), "content": document},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _window_open(conversation: Conversation, now: datetime) -> bool:
    return conversation.window_expires_at is not None and conversation.window_expires_at > now


def _template_spec(
    session: Session, organization_id: UUID, phone_number_id: UUID, content: TemplateContent
) -> TemplateSpec:
    try:
        spec = get_sendable_template(
            session,
            organization_id,
            phone_number_id=phone_number_id,
            template_id=content.template_id,
        )
        spec.build_payload(list(content.body_parameters))  # checks the parameter count
    except TemplateNotUsableError as exc:
        raise _not_sendable(exc.reason, **exc.details) from exc
    return spec


def _conversation_for(session: Session, command: OutboundCommand) -> Conversation:
    org = command.organization_id
    if command.conversation_id is not None:
        conversation = session.scalars(
            select(Conversation)
            .where(Conversation.organization_id == org, Conversation.id == command.conversation_id)
            .with_for_update()
        ).one_or_none()
        if conversation is None:
            raise ConversationNotFoundError
        return conversation
    if command.phone_number_id is None or command.to is None:
        raise _not_sendable("recipient_missing")
    wa_id = normalize_wa_id(command.to)
    if wa_id is None:
        raise _not_sendable("recipient_invalid")
    identity = resolve_whatsapp_identity(
        session, org, wa_id=wa_id, bsuid=None, profile_name=None, source=ContactSource.OUTBOUND
    )
    return get_or_create_conversation(session, org, command.phone_number_id, identity)


def _validate_content(
    session: Session, settings: Settings, conversation: Conversation, command: OutboundCommand
) -> tuple[str, TemplateSpec | None]:
    if isinstance(command.content, TemplateContent):
        spec = _template_spec(
            session, command.organization_id, conversation.phone_number_id, command.content
        )
        return "template", spec
    if isinstance(command.content, MediaContent):
        return _validate_media(session, conversation, command.organization_id, command.content)
    body = command.content.body
    if not body.strip():
        raise _not_sendable("text_empty")
    if len(body) > settings.messaging_text_max_length:
        raise _not_sendable("text_too_long", max_length=settings.messaging_text_max_length)
    if not _window_open(conversation, utcnow()):
        # Outside the 24-hour window (or a new conversation) Meta only takes templates.
        raise _not_sendable("window_closed")
    return "text", None


def _validate_media(
    session: Session, conversation: Conversation, organization_id: UUID, content: MediaContent
) -> tuple[str, TemplateSpec | None]:
    media = session.scalars(
        select(MessageMedia).where(
            MessageMedia.organization_id == organization_id, MessageMedia.id == content.media_id
        )
    ).one_or_none()
    if media is None or media.direction is not MessageDirection.OUTBOUND:
        raise MediaNotFoundError  # a received file is never re-sent as if it were ours
    if media.kind not in SENDABLE_KINDS:
        raise _not_sendable("media_kind_not_sendable", kind=media.kind.value)
    if content.caption and media.kind not in CAPTION_KINDS:
        raise _not_sendable("caption_not_allowed", kind=media.kind.value)
    if not _window_open(conversation, utcnow()):
        raise _not_sendable("window_closed")
    return media.kind.value, None


def _attach_media(
    session: Session, organization_id: UUID, media_id: UUID, message: Message
) -> None:
    """Claim the file for this message. Locked, so two messages cannot claim one file."""
    media = session.scalars(
        select(MessageMedia)
        .where(MessageMedia.organization_id == organization_id, MessageMedia.id == media_id)
        .with_for_update()
    ).one()
    if media.message_id is not None:
        raise MediaAlreadyUsedError
    if media.state is not MediaState.AVAILABLE:
        raise MediaNotAvailableError(details={"state": media.state.value})
    media.message_id = message.id


def submit(
    session: Session,
    settings: Settings,
    vault: CredentialVault,
    command: OutboundCommand,
    *,
    commit: bool = True,
) -> tuple[Message, bool]:
    """Validate, then queue. Returns ``(message, created)``; ``created`` is False when the same
    ``correlation_key`` already queued this exact message (a client retry).

    ``commit=False`` leaves the commit to the caller, so the message and the caller's own
    records (an automation run) are saved together or not at all."""
    org = command.organization_id
    organization = OrganizationService(session, settings).find_organization(org)
    if organization is None or organization.status is not OrganizationStatus.ACTIVE:
        raise _not_sendable("organization_inactive")

    conversation = _conversation_for(session, command)
    reason = active_pause_reason(session, org)
    if reason is not None:
        raise OutboundPausedError(details={"reason": reason})
    resolve_sender(session, org, conversation.phone_number_id, vault)  # raises with a reason

    identity = get_identity(session, org, conversation.identity_id)
    if identity is None or identity.identifier_type is not IdentityType.WA_ID:
        # BSUID-only customers can be answered once Meta supports sending to a BSUID.
        raise _not_sendable("recipient_has_no_phone_number")

    message_type, spec = _validate_content(session, settings, conversation, command)
    document = _content_document(command.content, spec)
    fingerprint = _request_fingerprint(conversation.id, document)
    if command.correlation_key:
        existing = _by_correlation_key(session, org, command.correlation_key)
        if existing is not None:
            return _replay(existing, fingerprint), False

    now = utcnow()
    message = Message(
        organization_id=org,
        conversation_id=conversation.id,
        phone_number_id=conversation.phone_number_id,
        direction=MessageDirection.OUTBOUND,
        source=command.source,
        message_type=message_type,
        content={**document, "request_fingerprint": fingerprint},
        correlation_key=command.correlation_key,
        created_by_user_id=command.created_by_user_id,
        occurred_at=now,
        processing_state=ProcessingState.QUEUED,
        next_attempt_at=now,
    )
    try:
        with session.begin_nested():
            session.add(message)
            if isinstance(command.content, MediaContent):
                session.flush()
                _attach_media(session, org, command.content.media_id, message)
    except IntegrityError:
        # Two requests with the same key raced: the other one won. Return its message.
        if not command.correlation_key:  # pragma: no cover  # nothing else is unique here
            raise
        winner = _by_correlation_key(session, org, command.correlation_key)
        if winner is None:  # pragma: no cover
            raise
        return _replay(winner, fingerprint), False

    outbox.add_event(
        session,
        event_type=OUTBOUND_QUEUED,
        aggregate_type="message",
        aggregate_id=message.id,
        organization_id=org,
        payload={"message_id": str(message.id)},
    )
    if command.source is MessageSource.INBOX_AGENT:
        # A person answered: automations stay out until someone resumes them.
        pause_automation(
            session, conversation, user_id=command.created_by_user_id, reason="agent_replied"
        )
    queue_conversation_hint(session, conversation, CONVERSATION_MESSAGE)
    if commit:
        session.commit()
    else:
        session.flush()
    return message, True


def _by_correlation_key(session: Session, organization_id: UUID, key: str) -> Message | None:
    return session.scalars(
        select(Message).where(
            Message.organization_id == organization_id, Message.correlation_key == key
        )
    ).one_or_none()


def _replay(existing: Message, fingerprint: str) -> Message:
    if existing.content.get("request_fingerprint") != fingerprint:
        raise CorrelationKeyConflictError
    return existing


# --- delivery (worker) ---------------------------------------------------------------------------


class DeliveryOutcome(StrEnum):
    SKIPPED = "skipped"  # not ours to send (already sending/sent/decided) or not due yet
    HELD = "held"  # a kill switch is on; the sweeper retries later
    RATE_LIMITED = "rate_limited"  # re-enqueue after ``retry_in`` seconds
    ACCEPTED = "accepted"
    RETRY_WAIT = "retry_wait"  # never reached Meta; try again after ``retry_in``
    ABANDONED = "abandoned"
    REJECTED = "rejected"
    UNKNOWN_OUTCOME = "unknown_outcome"


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    outcome: DeliveryOutcome
    retry_in: float | None = None


@dataclass(frozen=True, slots=True)
class _Prepared:
    sender: Sender
    payload: dict[str, Any]
    attempt: int


@dataclass(frozen=True, slots=True)
class _NeedsMediaUpload:
    """The message's file must be given to Meta before the message can be sent."""

    sender: Sender
    media_id: UUID
    storage_key: str
    mime_type: str
    filename: str


class Deliverer:
    """The worker side of sending. Dependencies are injected so tests use the fake Meta."""

    def __init__(
        self,
        session: Session,
        settings: Settings,
        *,
        client: MetaGraphClient,
        vault: CredentialVault,
        bucket: TokenBucket,
        storage: ObjectStorage | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.client = client
        self.vault = vault
        self.bucket = bucket
        self._storage = storage

    @property
    def storage(self) -> ObjectStorage:
        if self._storage is None:
            self._storage = get_object_storage()
        return self._storage

    def _lock(self, organization_id: UUID, message_id: UUID) -> Message | None:
        return self.session.scalars(
            select(Message)
            .where(
                Message.organization_id == organization_id,
                Message.id == message_id,
                Message.direction == MessageDirection.OUTBOUND,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one_or_none()

    def deliver(self, organization_id: UUID, message_id: UUID) -> DeliveryResult:
        bind_tenant(self.session, organization_id)
        prepared = self._prepare(organization_id, message_id)
        if isinstance(prepared, _NeedsMediaUpload):
            self.session.commit()
            uploaded = self._upload_media(organization_id, message_id, prepared)
            if uploaded is not None:
                self.session.commit()
                return uploaded
            prepared = self._prepare(organization_id, message_id)
            if isinstance(prepared, _NeedsMediaUpload):  # pragma: no cover  # just uploaded
                prepared = self._reject_now(organization_id, message_id, "media_upload_lost")
        if isinstance(prepared, DeliveryResult):
            queue_message_hint(self.session, organization_id, message_id)
            self.session.commit()
            return prepared
        queue_message_hint(self.session, organization_id, message_id)
        self.session.commit()  # SENDING is durable BEFORE we talk to Meta

        wamid: str | None = None
        error: BaseException | None = None
        try:
            wamid = self.client.send_message(
                prepared.sender.access_token, prepared.sender.meta_phone_number_id, prepared.payload
            )
        except Exception as exc:  # every failure is classified below
            error = exc
        result = self._record(organization_id, message_id, prepared.attempt, wamid, error)
        queue_message_hint(self.session, organization_id, message_id)
        self.session.commit()
        return result

    def _reject_now(self, organization_id: UUID, message_id: UUID, reason: str) -> DeliveryResult:
        message = self._lock(organization_id, message_id)
        if message is None or message.processing_state not in {
            ProcessingState.QUEUED,
            ProcessingState.RETRY_WAIT,
        }:
            return DeliveryResult(DeliveryOutcome.SKIPPED)
        message.processing_state = ProcessingState.REJECTED
        message.next_attempt_at = None
        message.last_error_code = reason[:64]
        return DeliveryResult(DeliveryOutcome.REJECTED)

    def _upload_media(
        self, organization_id: UUID, message_id: UUID, job: _NeedsMediaUpload
    ) -> DeliveryResult | None:
        """Give Meta a copy of the message's file. Nothing reaches the customer here, so a
        failure is safe to retry (bounded by ``media_download_max_attempts``). Returns None
        when the file is uploaded and the message can go on to be sent."""
        media = self.session.scalars(
            select(MessageMedia)
            .where(MessageMedia.organization_id == organization_id, MessageMedia.id == job.media_id)
            .with_for_update()
        ).one()
        media.attempt_count += 1
        attempt = media.attempt_count
        self.session.commit()

        meta_media_id: str | None = None
        retryable_code: str | None = None
        final_code: str | None = None
        try:
            with spooled_file() as file, self.storage.open(job.storage_key) as stored:
                while chunk := stored.read(1024 * 1024):
                    file.write(chunk)
                file.seek(0)
                meta_media_id = self.client.upload_media(
                    job.sender.access_token,
                    job.sender.meta_phone_number_id,
                    file,
                    mime_type=job.mime_type,
                    filename=job.filename,
                )
        except ObjectNotFoundError:
            final_code = "media_missing"
        except (MetaTransientError, StorageUnavailableError) as exc:
            retryable_code = exc.code.lower()
        except MetaApiError as exc:
            final_code = f"media_upload_rejected_meta_{exc.meta_code or exc.error_kind.value}"

        if meta_media_id is not None:
            media = self.session.scalars(
                select(MessageMedia)
                .where(
                    MessageMedia.organization_id == organization_id,
                    MessageMedia.id == job.media_id,
                )
                .with_for_update()
            ).one()
            media.meta_media_id = meta_media_id
            media.meta_uploaded_at = utcnow()
            self.session.commit()
            return None
        if final_code is None and attempt >= self.settings.media_download_max_attempts:
            final_code = "media_upload_failed"
        if final_code is not None:
            return self._reject_now(organization_id, message_id, final_code)

        message = self._lock(organization_id, message_id)
        if message is None:  # pragma: no cover
            return DeliveryResult(DeliveryOutcome.SKIPPED)
        delay = min(_MAX_RETRY_DELAY_SECONDS, 5 * 2 ** (attempt - 1))
        message.next_attempt_at = utcnow() + timedelta(seconds=delay)
        message.last_error_code = (retryable_code or "media_upload_failed")[:64]
        return DeliveryResult(DeliveryOutcome.RETRY_WAIT, float(delay))

    def _media_payload(
        self, organization_id: UUID, message: Message, sender: Sender
    ) -> dict[str, Any] | _NeedsMediaUpload | str:
        """The message's file as Meta wants it, or what must happen first, or why not."""
        media = self.session.scalars(
            select(MessageMedia).where(
                MessageMedia.organization_id == organization_id,
                MessageMedia.message_id == message.id,
            )
        ).one_or_none()
        if media is None or media.state is not MediaState.AVAILABLE or not media.mime_type:
            return "media_not_available"
        if media.meta_media_id is None:
            return _NeedsMediaUpload(
                sender=sender,
                media_id=media.id,
                storage_key=media.storage_key,
                mime_type=media.mime_type,
                filename=media.filename or f"{media.kind.value}-{media.id}",
            )
        body: dict[str, Any] = {"id": media.meta_media_id}
        caption = message.content.get("caption")
        if caption and media.kind in CAPTION_KINDS:
            body["caption"] = str(caption)
        if media.kind is MediaKind.DOCUMENT and media.filename:
            body["filename"] = media.filename
        return {"type": media.kind.value, media.kind.value: body}

    def _prepare(  # noqa: PLR0911, PLR0912, PLR0915  # one guard clause per reason not to send
        self, organization_id: UUID, message_id: UUID
    ) -> _Prepared | _NeedsMediaUpload | DeliveryResult:
        now = utcnow()
        message = self._lock(organization_id, message_id)
        if message is None or message.processing_state not in {
            ProcessingState.QUEUED,
            ProcessingState.RETRY_WAIT,
        }:
            return DeliveryResult(DeliveryOutcome.SKIPPED)
        if message.next_attempt_at is not None and message.next_attempt_at > now:
            return DeliveryResult(
                DeliveryOutcome.SKIPPED, (message.next_attempt_at - now).total_seconds()
            )

        def hold(reason: str) -> DeliveryResult:
            assert message is not None  # noqa: S101
            message.next_attempt_at = now + timedelta(
                seconds=self.settings.messaging_paused_recheck_seconds
            )
            message.last_error_code = reason
            return DeliveryResult(DeliveryOutcome.HELD)

        def reject(reason: str, detail: dict[str, Any] | None = None) -> DeliveryResult:
            assert message is not None  # noqa: S101
            message.processing_state = ProcessingState.REJECTED
            message.next_attempt_at = None
            message.last_error_code = reason[:64]
            message.last_error_detail = detail
            return DeliveryResult(DeliveryOutcome.REJECTED)

        pause = active_pause_reason(self.session, organization_id)
        if pause is not None:
            return hold(pause)
        organization = OrganizationService(self.session, self.settings).find_organization(
            organization_id
        )
        if organization is None or organization.status is not OrganizationStatus.ACTIVE:
            return reject("organization_inactive")
        try:
            sender = resolve_sender(
                self.session, organization_id, message.phone_number_id, self.vault
            )
        except SenderNotUsableError as exc:
            reason = str(exc.details.get("reason", "unknown"))
            if reason == "number_paused":
                return hold(PAUSED_NUMBER)
            return reject(f"sender_{reason}")

        conversation = self.session.scalars(
            select(Conversation).where(
                Conversation.organization_id == organization_id,
                Conversation.id == message.conversation_id,
            )
        ).one()
        identity = get_identity(self.session, organization_id, conversation.identity_id)
        if identity is None or identity.identifier_type is not IdentityType.WA_ID:
            return reject("recipient_has_no_phone_number")

        payload: dict[str, Any] = {
            "recipient_type": "individual",
            "to": identity.identifier_value,
            # Comes back in status webhooks: finds this message even before we know its wamid.
            "biz_opaque_callback_data": str(message.id),
        }
        if message.message_type == "text":
            if not _window_open(conversation, now):
                return reject("window_closed")
            payload |= {
                "type": "text",
                "text": {"body": str(message.content.get("body", "")), "preview_url": False},
            }
        elif message.message_type == "template":
            try:
                spec = get_sendable_template(
                    self.session,
                    organization_id,
                    phone_number_id=message.phone_number_id,
                    template_id=UUID(str(message.content.get("template_id"))),
                )
                template = spec.build_payload(
                    [str(value) for value in message.content.get("body_parameters") or []]
                )
            except TemplateNotUsableError as exc:
                return reject(exc.reason, exc.details or None)
            payload |= {"type": "template", "template": template}
        elif message.message_type in _MEDIA_TYPES:
            if not _window_open(conversation, now):
                return reject("window_closed")
            media_part = self._media_payload(organization_id, message, sender)
            if isinstance(media_part, str):
                return reject(media_part)
            if isinstance(media_part, _NeedsMediaUpload):
                return media_part
            payload |= media_part
        else:  # pragma: no cover  # submit only queues text, templates and media
            return reject("message_type_not_supported")

        per_second = self.settings.messaging_default_messages_per_second
        if sender.max_messages_per_second:
            per_second = min(per_second, sender.max_messages_per_second)
        wait = self.bucket.take(f"sender:{sender.phone_number_id}", per_second=per_second)
        if wait > 0:
            message.next_attempt_at = now + timedelta(seconds=wait)
            return DeliveryResult(DeliveryOutcome.RATE_LIMITED, wait)

        message.processing_state = ProcessingState.SENDING
        message.attempt_count += 1
        message.sending_started_at = now
        message.next_attempt_at = None
        return _Prepared(sender=sender, payload=payload, attempt=message.attempt_count)

    def _record(  # noqa: PLR0911  # one return per final state
        self,
        organization_id: UUID,
        message_id: UUID,
        attempt: int,
        wamid: str | None,
        error: BaseException | None,
    ) -> DeliveryResult:
        now = utcnow()
        message = self._lock(organization_id, message_id)
        if message is None:  # pragma: no cover  # messages are never deleted
            return DeliveryResult(DeliveryOutcome.SKIPPED)

        if wamid is not None:
            # A status webhook may already have recorded the acceptance; that is fine.
            if message.wamid is None:
                message.wamid = wamid
            message.processing_state = ProcessingState.ACCEPTED_BY_META
            message.accepted_at = message.accepted_at or now
            message.last_error_code = None
            message.last_error_detail = None
            conversation = self.session.scalars(
                select(Conversation)
                .where(
                    Conversation.organization_id == organization_id,
                    Conversation.id == message.conversation_id,
                )
                .with_for_update()
            ).one()
            conversation.last_outbound_at = now
            if conversation.last_message_at is None or now >= conversation.last_message_at:
                conversation.last_message_at = now
                conversation.last_message_preview = _preview(message)
            return DeliveryResult(DeliveryOutcome.ACCEPTED)

        if message.processing_state is not ProcessingState.SENDING:
            # The sweeper or a status webhook got here first. Their verdict stands.
            return DeliveryResult(DeliveryOutcome.SKIPPED)

        if isinstance(error, MetaTransientError):
            # Only raised when the request provably did not reach Meta, or Meta answered
            # with a temporary error: trying again cannot cause a duplicate.
            message.last_error_code = error.code.lower()[:64]
            message.last_error_detail = error.diagnostic
            if attempt >= self.settings.messaging_max_send_attempts:
                message.processing_state = ProcessingState.ABANDONED
                return DeliveryResult(DeliveryOutcome.ABANDONED)
            delay = min(_MAX_RETRY_DELAY_SECONDS, 5 * 2 ** (attempt - 1))
            message.processing_state = ProcessingState.RETRY_WAIT
            message.next_attempt_at = now + timedelta(seconds=delay)
            return DeliveryResult(DeliveryOutcome.RETRY_WAIT, float(delay))

        if isinstance(error, MetaApiError) and not isinstance(error, MetaOutcomeUnknownError):
            # Meta answered with a permanent error: it did not take the message.
            message.processing_state = ProcessingState.REJECTED
            message.last_error_code = f"meta_{error.meta_code or error.error_kind.value}"[:64]
            message.last_error_detail = error.diagnostic
            return DeliveryResult(DeliveryOutcome.REJECTED)

        # Outcome unknown (lost answer), or a bug: Meta MAY have the message. A person decides.
        message.processing_state = ProcessingState.UNKNOWN_OUTCOME
        if isinstance(error, MetaApiError):
            message.last_error_code = error.code.lower()[:64]
            message.last_error_detail = error.diagnostic
        else:
            message.last_error_code = "unexpected_error"
            message.last_error_detail = {"exception": type(error).__name__}
            logger.error(
                "messaging.send_unexpected_error",
                message_id=str(message_id),
                exception=type(error).__name__,
            )
        return DeliveryResult(DeliveryOutcome.UNKNOWN_OUTCOME)


def _preview(message: Message) -> str:
    if message.message_type == "text":
        return str(message.content.get("body", ""))[:200]
    if message.message_type in _MEDIA_TYPES:
        caption = message.content.get("caption")
        return (
            f"[{message.message_type}] {caption}"[:200] if caption else f"[{message.message_type}]"
        )
    return f"[template: {message.content.get('name', '')}]"[:200]


# --- sweeper -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SweepResult:
    due: list[tuple[UUID, UUID]]  # (organization_id, message_id) to dispatch again
    marked_unknown: int


def sweep(session: Session, settings: Settings, *, limit: int = 500) -> SweepResult:
    """Platform job: find due work, and flag sends a crashed worker left in SENDING."""
    now = utcnow()
    stuck_before = now - timedelta(seconds=settings.messaging_sending_stuck_after_seconds)
    with platform_scope(session):
        marked = session.execute(
            update(Message)
            .where(
                Message.processing_state == ProcessingState.SENDING,
                Message.sending_started_at < stuck_before,
            )
            .values(processing_state=ProcessingState.UNKNOWN_OUTCOME, last_error_code="worker_lost")
        )
        due = session.execute(
            select(Message.organization_id, Message.id)
            .where(
                Message.processing_state.in_([ProcessingState.QUEUED, ProcessingState.RETRY_WAIT]),
                or_(Message.next_attempt_at.is_(None), Message.next_attempt_at <= now),
            )
            .order_by(Message.next_attempt_at)
            .limit(limit)
        ).all()
    session.commit()
    marked_count = int(getattr(marked, "rowcount", 0) or 0)
    if marked_count:
        logger.warning("messaging.sends_marked_unknown", count=marked_count)
    return SweepResult(due=[(row[0], row[1]) for row in due], marked_unknown=marked_count)


# --- human decision ------------------------------------------------------------------------------


class ResolveAction(StrEnum):
    RETRY = "retry"
    ABANDON = "abandon"


def resolve_unknown_outcome(
    session: Session,
    organization_id: UUID,
    message_id: UUID,
    *,
    action: ResolveAction,
    reason: str,
    actor: AuditActor,
) -> Message:
    """A person checked (e.g. with the customer) and decides: send again, or give up."""
    message = session.scalars(
        select(Message)
        .where(
            Message.organization_id == organization_id,
            Message.id == message_id,
            Message.direction == MessageDirection.OUTBOUND,
        )
        .with_for_update()
    ).one_or_none()
    if message is None:
        raise MessageNotFoundError
    if message.processing_state is not ProcessingState.UNKNOWN_OUTCOME:
        raise MessageNotAwaitingDecisionError(
            details={"processing_state": str(message.processing_state)}
        )
    if action is ResolveAction.RETRY:
        message.processing_state = ProcessingState.QUEUED
        message.next_attempt_at = utcnow()
        outbox.add_event(
            session,
            event_type=OUTBOUND_QUEUED,
            aggregate_type="message",
            aggregate_id=message.id,
            organization_id=organization_id,
            payload={"message_id": str(message.id)},
        )
    else:
        message.processing_state = ProcessingState.ABANDONED
        message.next_attempt_at = None
    record_audit(
        session,
        actor=actor,
        action="messaging.unknown_outcome_resolved",
        organization_id=organization_id,
        entity_type="message",
        entity_id=message.id,
        summary={"action": action.value, "reason": reason[:500]},
    )
    queue_message_hint(session, organization_id, message.id)
    session.commit()
    return message
