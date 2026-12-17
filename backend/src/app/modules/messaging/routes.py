"""Inbox, media and kill-switch endpoints (spec sections 10, 11 and 24.4; Phase 4b media).

Phase 4 exposes the inbox to supervisors (``inbox.supervise``, held by org admins only today). Agent
assignment and the ``inbox.handle`` rules arrive with the inbox UI in Phase 6.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.storage import ObjectStorage, get_object_storage
from app.infrastructure.web.dependencies import AppSettings, DbSession, IdempotencyKey
from app.modules.identity import (
    OrgAccess,
    Permission,
    PlatformPermission,
    Principal,
    require_org_access,
    require_platform_permission,
)
from app.modules.messaging import media as media_files
from app.modules.messaging import pauses
from app.modules.messaging.exceptions import MediaTooLargeError
from app.modules.messaging.models import ConversationStatus
from app.modules.messaging.schemas import (
    ConversationRead,
    ConversationStart,
    MediaDownloadLink,
    MediaRead,
    MessageCreate,
    MessageRead,
    OutboundPauseRead,
    OutboundPauseSet,
    UnknownOutcomeResolve,
)
from app.modules.messaging.service import MessagingService, media_read
from app.modules.organizations import OrganizationNotFoundError, OrganizationService
from app.modules.whatsapp_accounts import CredentialVault

router = APIRouter(prefix="/organizations/{organization_id}", tags=["messaging"])
platform_router = APIRouter(prefix="/platform/outbound-pauses", tags=["platform"])

Supervise = Annotated[OrgAccess, Depends(require_org_access(Permission.INBOX_SUPERVISE))]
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


def _replayed(response: Response, created: bool) -> None:
    if not created:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"


@router.get("/conversations", summary="List conversations, most recent activity first")
def list_conversations(
    access: Supervise,
    service: Service,
    page: Paging,
    conversation_status: Annotated[ConversationStatus | None, Query(alias="status")] = None,
) -> Page[ConversationRead]:
    return service.list_conversations(access.organization_id, page, status=conversation_status)


@router.get("/conversations/{conversation_id}", summary="Get one conversation")
def get_conversation(
    conversation_id: UUID, access: Supervise, service: Service
) -> ConversationRead:
    return service.get_conversation(access.organization_id, conversation_id)


@router.get(
    "/conversations/{conversation_id}/messages",
    summary="List a conversation's messages, newest first",
)
def list_messages(
    conversation_id: UUID, access: Supervise, service: Service, page: Paging
) -> Page[MessageRead]:
    return service.list_messages(access.organization_id, conversation_id, page)


@router.post(
    "/conversations/{conversation_id}/messages",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a reply (text inside the 24-hour window, or an approved template)",
)
def send_message(
    conversation_id: UUID,
    body: MessageCreate,
    response: Response,
    access: Supervise,
    service: Service,
    idempotency_key: IdempotencyKey,
) -> MessageRead:
    message, created = service.send_in_conversation(
        access.organization_id,
        conversation_id,
        body,
        user_id=access.principal.user_id,
        idempotency_key=idempotency_key,
    )
    _replayed(response, created)
    return message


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
    access: Supervise,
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
def get_media(media_id: UUID, access: Supervise, session: DbSession) -> MediaRead:
    return media_read(media_files.get_media(session, access.organization_id, media_id))


@router.get(
    "/media/{media_id}/download-url",
    summary="Get a short-lived link to download a file",
    description="Only for files in the `available` state. The link downloads the file (it is "
    "never shown in the browser) and stops working after a few minutes.",
)
def get_media_download_url(
    media_id: UUID, access: Supervise, session: DbSession, settings: AppSettings, storage: Storage
) -> MediaDownloadLink:
    link = media_files.download_link(session, settings, storage, access.organization_id, media_id)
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
