"""Inbox, media, live updates and kill-switch endpoints (spec sections 10, 11 and 24.4).

Conversations need ``inbox.handle`` and are scoped by team (see ``inbox``); starting a new
conversation, deciding about unknown send outcomes and deleting files stay with
``inbox.supervise`` (admins).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.db.session import get_database
from app.db.tenancy import bind_tenant
from app.infrastructure import realtime
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.redis import get_redis
from app.infrastructure.storage import ObjectStorage, get_object_storage
from app.infrastructure.web.dependencies import AppSettings, DbSession, IdempotencyKey
from app.modules.identity import (
    OrgAccess,
    Permission,
    PlatformPermission,
    Principal,
    require_org_access,
    require_platform_permission,
    session_family_active,
)
from app.modules.messaging import media as media_files
from app.modules.messaging import pauses
from app.modules.messaging.exceptions import MediaTooLargeError, StreamTicketInvalidError
from app.modules.messaging.inbox import (
    ConversationFilters,
    Inbox,
    InboxScope,
    scope_for_access,
    scope_for_member,
)
from app.modules.messaging.models import ConversationStatus
from app.modules.messaging.schemas import (
    ConversationAssigneeSet,
    ConversationEventRead,
    ConversationNoteCreate,
    ConversationNoteRead,
    ConversationRead,
    ConversationStart,
    ConversationStatusSet,
    ConversationTeamSet,
    MediaDownloadLink,
    MediaRead,
    MessageCreate,
    MessageRead,
    OutboundPauseRead,
    OutboundPauseSet,
    StreamTicketRead,
    UnknownOutcomeResolve,
)
from app.modules.messaging.service import MessagingService, media_read
from app.modules.organizations import OrganizationNotFoundError, OrganizationService
from app.modules.whatsapp_accounts import CredentialVault

router = APIRouter(prefix="/organizations/{organization_id}", tags=["messaging"])
platform_router = APIRouter(prefix="/platform/outbound-pauses", tags=["platform"])

Supervise = Annotated[OrgAccess, Depends(require_org_access(Permission.INBOX_SUPERVISE))]
Handle = Annotated[OrgAccess, Depends(require_org_access(Permission.INBOX_HANDLE))]
PauseManage = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.OUTBOUND_PAUSE))
]


def get_service(session: DbSession, settings: AppSettings) -> MessagingService:
    return MessagingService(session, settings, CredentialVault(get_secret_box()))


Service = Annotated[MessagingService, Depends(get_service)]


def get_storage() -> ObjectStorage:
    return get_object_storage()


Storage = Annotated[ObjectStorage, Depends(get_storage)]


def _page(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50, after: UUID | None = None
) -> PageParams:
    return PageParams(limit=limit, after=after)


Paging = Annotated[PageParams, Depends(_page)]


@contextmanager
def _own_session() -> Iterator[Session]:
    session = get_database().session_factory()
    try:
        yield session
    finally:
        session.close()


def stream_sessions() -> Callable[[], AbstractContextManager[Session]]:
    """Short sessions for the live stream's checks (the stream outlives its request)."""
    return _own_session


def _replayed(response: Response, created: bool) -> None:
    if not created:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"


def get_inbox(access: Handle, session: DbSession) -> Inbox:
    return Inbox(session, scope_for_access(session, access))


InboxOps = Annotated[Inbox, Depends(get_inbox)]


@router.get(
    "/conversations",
    summary="List the conversations you can see, most recent activity first",
    description="Admins see every conversation; team managers see their teams' conversations; "
    "agents see their teams' unassigned conversations and those assigned to them.",
)
def list_conversations(  # one parameter per filter
    inbox: InboxOps,
    page: Paging,
    conversation_status: Annotated[ConversationStatus | None, Query(alias="status")] = None,
    team_id: UUID | None = None,
    assignee: Annotated[
        str | None,
        Query(
            pattern=r"^(me|unassigned|[0-9a-fA-F-]{36})$",
            description="`me`, `unassigned`, or a user ID.",
        ),
    ] = None,
    phone_number_id: UUID | None = None,
    unread: bool | None = None,
) -> Page[ConversationRead]:
    return inbox.list_conversations(
        page,
        ConversationFilters(
            status=conversation_status,
            team_id=team_id,
            assignee=assignee,
            phone_number_id=phone_number_id,
            unread=unread,
        ),
    )


@router.get("/conversations/{conversation_id}", summary="Get one conversation")
def get_conversation(conversation_id: UUID, inbox: InboxOps) -> ConversationRead:
    return inbox.get(conversation_id)


@router.get(
    "/conversations/{conversation_id}/messages",
    summary="List a conversation's messages, newest first",
)
def list_messages(
    conversation_id: UUID, inbox: InboxOps, service: Service, page: Paging
) -> Page[MessageRead]:
    inbox.visible_conversation(conversation_id)
    return service.list_messages(inbox.org, conversation_id, page)


@router.post(
    "/conversations/{conversation_id}/messages",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a reply (text inside the 24-hour window, or an approved template)",
    description="A reply from a person pauses automations for this conversation until "
    "someone resumes them.",
)
def send_message(  # FastAPI dependencies
    conversation_id: UUID,
    body: MessageCreate,
    response: Response,
    inbox: InboxOps,
    service: Service,
    idempotency_key: IdempotencyKey,
) -> MessageRead:
    inbox.visible_conversation(conversation_id)
    message, created = service.send_in_conversation(
        inbox.org,
        conversation_id,
        body,
        user_id=inbox.scope.user_id,
        idempotency_key=idempotency_key,
    )
    _replayed(response, created)
    return message


@router.put("/conversations/{conversation_id}/status", summary="Open, pend or resolve")
def set_conversation_status(
    conversation_id: UUID, body: ConversationStatusSet, inbox: InboxOps
) -> ConversationRead:
    return inbox.set_status(conversation_id, body.status)


@router.put("/conversations/{conversation_id}/assignee", summary="Assign or unassign")
def set_conversation_assignee(
    conversation_id: UUID, body: ConversationAssigneeSet, inbox: InboxOps
) -> ConversationRead:
    return inbox.assign(conversation_id, body.assignee_user_id)


@router.put(
    "/conversations/{conversation_id}/team",
    summary="Move to another team's queue (team managers and admins)",
)
def set_conversation_team(
    conversation_id: UUID, body: ConversationTeamSet, inbox: InboxOps
) -> ConversationRead:
    return inbox.set_team(conversation_id, body.team_id)


@router.post(
    "/conversations/{conversation_id}/takeover",
    summary="Take over from automations (they stay paused until resumed)",
)
def take_over_conversation(conversation_id: UUID, inbox: InboxOps) -> ConversationRead:
    return inbox.take_over(conversation_id)


@router.post(
    "/conversations/{conversation_id}/resume-automation",
    summary="Let automations answer this conversation again",
)
def resume_conversation_automation(conversation_id: UUID, inbox: InboxOps) -> ConversationRead:
    return inbox.resume_automation(conversation_id)


@router.post("/conversations/{conversation_id}/read", summary="Mark as read (unread count 0)")
def mark_conversation_read(conversation_id: UUID, inbox: InboxOps) -> ConversationRead:
    return inbox.mark_read(conversation_id)


@router.get("/conversations/{conversation_id}/notes", summary="List internal notes, newest first")
def list_conversation_notes(
    conversation_id: UUID, inbox: InboxOps, page: Paging
) -> Page[ConversationNoteRead]:
    return inbox.list_notes(conversation_id, page)


@router.post(
    "/conversations/{conversation_id}/notes",
    status_code=status.HTTP_201_CREATED,
    summary="Add an internal note (never sent to the customer)",
)
def add_conversation_note(
    conversation_id: UUID, body: ConversationNoteCreate, inbox: InboxOps
) -> ConversationNoteRead:
    return inbox.add_note(conversation_id, body.body)


@router.get(
    "/conversations/{conversation_id}/events",
    summary="List the conversation's handling history, newest first",
)
def list_conversation_events(
    conversation_id: UUID, inbox: InboxOps, page: Paging
) -> Page[ConversationEventRead]:
    return inbox.list_events(conversation_id, page)


# --- live updates (Server-Sent Events) -----------------------------------------------------------


@router.post(
    "/inbox/stream-tickets",
    status_code=status.HTTP_201_CREATED,
    summary="Get a one-time ticket to open the live updates stream",
)
def create_stream_ticket(access: Handle, settings: AppSettings) -> StreamTicketRead:
    ticket = realtime.issue_ticket(
        get_redis(),
        {
            "organization_id": str(access.organization_id),
            "user_id": str(access.principal.user_id),
            "session_family_id": str(access.principal.session_family_id),
        },
        ttl_seconds=settings.inbox_stream_ticket_ttl_seconds,
    )
    return StreamTicketRead(ticket=ticket.ticket, expires_in=ticket.ttl_seconds)


StreamSessions = Annotated[Callable[[], AbstractContextManager[Session]], Depends(stream_sessions)]


@router.get(
    "/inbox/stream",
    summary="Live updates for the inbox (Server-Sent Events)",
    description="Open with `EventSource` and a ticket from `POST /inbox/stream-tickets`. "
    "Events: `ready` once listening, `hint` (`{id, type, entity_id, ts}`: refetch that "
    "conversation through the API), and `end` with a `reason` (`reconnect`: open a new "
    "stream; `access_revoked`: stop). Hints carry no content and may be lost, so refetch "
    "after reconnecting.",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def inbox_stream(
    organization_id: UUID,
    request: Request,
    settings: AppSettings,
    sessions: StreamSessions,
    ticket: Annotated[str, Query(max_length=128)],
) -> StreamingResponse:
    claims = await run_in_threadpool(realtime.consume_ticket, get_redis(), ticket)
    if claims is None or claims.get("organization_id") != str(organization_id):
        raise StreamTicketInvalidError
    try:
        user_id = UUID(claims["user_id"])
        family_id = UUID(claims["session_family_id"])
    except (KeyError, ValueError):
        raise StreamTicketInvalidError from None

    def current_scope() -> InboxScope | None:
        with sessions() as session:
            bind_tenant(session, organization_id)
            if not session_family_active(session, family_id):
                return None
            return scope_for_member(session, organization_id, user_id)

    scope = await run_in_threadpool(current_scope)
    if scope is None:
        raise StreamTicketInvalidError
    holder = {"scope": scope}

    def may_see(hint: dict[str, Any]) -> bool:
        return holder["scope"].may_see_hint(hint)  # the scope as of the latest re-check

    async def still_allowed() -> bool:
        fresh = await run_in_threadpool(current_scope)
        if fresh is None:
            return False
        holder["scope"] = fresh  # team changes apply to the next hint
        return True

    source = await realtime.RedisHintSource(
        settings.redis_url.get_secret_value(), realtime.channel_for(organization_id)
    ).open()
    events = realtime.run_stream(
        source,
        may_see=may_see,
        still_allowed=still_allowed,
        is_disconnected=request.is_disconnected,
        timings=realtime.StreamTimings(
            max_seconds=settings.inbox_stream_max_seconds,
            heartbeat_seconds=settings.inbox_stream_heartbeat_seconds,
            recheck_seconds=settings.inbox_stream_recheck_seconds,
        ),
    )
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/messages",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Message a customer first, with an approved template",
)
def start_conversation(
    body: ConversationStart,
    response: Response,
    access: Supervise,
    service: Service,
    idempotency_key: IdempotencyKey,
) -> MessageRead:
    message, created = service.start_conversation(
        access.organization_id,
        body,
        user_id=access.principal.user_id,
        idempotency_key=idempotency_key,
    )
    _replayed(response, created)
    return message


@router.post(
    "/messages/{message_id}/resolve",
    summary="Decide what to do with a message whose sending outcome is unknown",
)
def resolve_unknown_outcome(
    message_id: UUID, body: UnknownOutcomeResolve, access: Supervise, service: Service
) -> MessageRead:
    return service.resolve_unknown_outcome(
        access.organization_id, message_id, body, actor=access.audit_actor
    )


# --- media (Phase 4b) ----------------------------------------------------------------------------

_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "description": "The file's bytes as the whole body. `Content-Type` must be the "
        "file's type, for example `image/jpeg` or `application/pdf`.",
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


@router.post(
    "/media",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a file to send in a message",
    description="Send the file as the raw request body. Allowed: JPEG and PNG images (5 MB), "
    "AAC, AMR, MP3, M4A and OGG audio (16 MB), MP4 and 3GP video (16 MB), and PDF, text, Word, "
    "Excel and PowerPoint documents (100 MB). The file's first bytes must match its type. "
    "Then send it with a `media` message. Uploads not sent within a day are deleted.",
    openapi_extra=_UPLOAD_BODY,
)
async def upload_media(
    request: Request,
    access: Handle,
    session: DbSession,
    settings: AppSettings,
    storage: Storage,
    filename: Annotated[str | None, Query(max_length=255)] = None,
) -> MediaRead:
    declared_mime = request.headers.get("content-type", "")
    kind, limit = media_files.upload_limit(settings, declared_mime)

    def too_large() -> MediaTooLargeError:
        return MediaTooLargeError(details={"max_bytes": limit, "kind": kind.value})

    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit:
        raise too_large()  # refuse before reading anything
    with media_files.spooled_file() as file:
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > limit:
                raise too_large()  # whatever Content-Length claimed
            file.write(chunk)
        stored = await run_in_threadpool(
            media_files.store_upload,
            session,
            settings,
            storage,
            access.organization_id,
            file=file,
            declared_mime=declared_mime,
            filename=filename,
            created_by_user_id=access.principal.user_id,
        )
    return media_read(stored)


@router.get("/media/{media_id}", summary="Get a file's details and state")
def get_media(media_id: UUID, inbox: InboxOps, session: DbSession) -> MediaRead:
    media = media_files.get_media(session, inbox.org, media_id)
    inbox.require_media_visible(media)
    return media_read(media)


@router.get(
    "/media/{media_id}/download-url",
    summary="Get a short-lived link to download a file",
    description="Only for files in the `available` state. The link downloads the file (it is "
    "never shown in the browser) and stops working after a few minutes.",
)
def get_media_download_url(
    media_id: UUID, inbox: InboxOps, session: DbSession, settings: AppSettings, storage: Storage
) -> MediaDownloadLink:
    inbox.require_media_visible(media_files.get_media(session, inbox.org, media_id))
    link = media_files.download_link(session, settings, storage, inbox.org, media_id)
    return MediaDownloadLink(url=link.url, expires_at=link.expires_at)


@router.delete(
    "/media/{media_id}",
    summary="Delete a stored file",
    description="Removes our stored copy. The message keeps showing that it had a file.",
)
def delete_media(
    media_id: UUID, access: Supervise, session: DbSession, storage: Storage
) -> MediaRead:
    deleted = media_files.delete_media(
        session, storage, access.organization_id, media_id, actor=access.audit_actor
    )
    return media_read(deleted)


# --- platform kill switches ----------------------------------------------------------------------


@platform_router.get("", summary="List active sending pauses")
def list_pauses(_principal: PauseManage, session: DbSession) -> list[OutboundPauseRead]:
    return [OutboundPauseRead.model_validate(pause) for pause in pauses.list_pauses(session)]


@platform_router.put("/platform", summary="Pause all outbound sending on the platform")
def pause_platform(
    body: OutboundPauseSet, principal: PauseManage, session: DbSession
) -> OutboundPauseRead:
    pause = pauses.set_pause(
        session,
        actor=principal.audit_actor(as_platform=True),
        organization_id=None,
        reason=body.reason,
    )
    return OutboundPauseRead.model_validate(pause)


@platform_router.delete(
    "/platform", status_code=status.HTTP_204_NO_CONTENT, summary="Resume platform sending"
)
def resume_platform(principal: PauseManage, session: DbSession) -> None:
    pauses.clear_pause(session, actor=principal.audit_actor(as_platform=True), organization_id=None)


@platform_router.put(
    "/organizations/{organization_id}", summary="Pause outbound sending for one organization"
)
def pause_organization(
    organization_id: UUID,
    body: OutboundPauseSet,
    principal: PauseManage,
    session: DbSession,
    settings: AppSettings,
) -> OutboundPauseRead:
    if OrganizationService(session, settings).find_organization(organization_id) is None:
        raise OrganizationNotFoundError
    pause = pauses.set_pause(
        session,
        actor=principal.audit_actor(as_platform=True),
        organization_id=organization_id,
        reason=body.reason,
    )
    return OutboundPauseRead.model_validate(pause)


@platform_router.delete(
    "/organizations/{organization_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Resume outbound sending for one organization",
)
def resume_organization(organization_id: UUID, principal: PauseManage, session: DbSession) -> None:
    pauses.clear_pause(
        session, actor=principal.audit_actor(as_platform=True), organization_id=organization_id
    )
