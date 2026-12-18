"""Platform console endpoints (``/platform/...``) and the organization's view of support access.

Permissions: reading needs ``platform.operations.read``; replaying, reprocessing and changing an
organization's status need ``platform.operations.manage``; number pauses need
``platform.outbound.pause``; opening support access needs ``platform.support_access``.
Everything that changes something is audited.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.core.errors import NotFoundError
from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.core.time import utcnow
from app.infrastructure.audit import record_audit
from app.infrastructure.outbox import (
    OutboxStatus,
    list_outbox_events,
    outbox_stats,
    requeue_dead_event,
)
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.modules.bulk import active_run_counts
from app.modules.identity import (
    OrgAccess,
    Permission,
    PlatformPermission,
    Principal,
    SupportAccessGrant,
    end_grant,
    list_organization_grants,
    list_user_grants,
    open_grant,
    require_org_access,
    require_platform_permission,
)
from app.modules.messaging import pause_overview, recent_outbound_outcomes
from app.modules.operations.schemas import (
    NumberPauseSet,
    OrganizationHealthRead,
    OrganizationStatusSet,
    OutboxEventRead,
    OutboxSummaryRead,
    OverviewRead,
    PhoneNumberHealthRead,
    SupportGrantCreate,
    SupportGrantRead,
    WebhookEventRead,
    WebhookSummaryRead,
)
from app.modules.organizations import (
    OrganizationNotFoundError,
    OrganizationRead,
    OrganizationService,
)
from app.modules.webhooks import (
    WebhookProcessingState,
    list_review_events,
    reprocess_event,
    webhook_backlog,
)
from app.modules.whatsapp_accounts import (
    connection_health,
    organization_numbers,
    set_number_paused,
)

router = APIRouter(prefix="/platform/operations", tags=["platform-operations"])
support_router = APIRouter(prefix="/platform/support-access", tags=["platform-operations"])
org_support_router = APIRouter(
    prefix="/organizations/{organization_id}/support-access", tags=["audit"]
)

OpsRead = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.OPERATIONS_READ))
]
OpsManage = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.OPERATIONS_MANAGE))
]
PauseManage = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.OUTBOUND_PAUSE))
]
Support = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.SUPPORT_ACCESS))
]
OrgAuditRead = Annotated[OrgAccess, Depends(require_org_access(Permission.AUDIT_READ))]
OrgAdmin = Annotated[OrgAccess, Depends(require_org_access(Permission.ORGANIZATION_UPDATE))]
Limit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
Before = Annotated[UUID | None, Query(description="Cursor: next_cursor of the previous page")]


class OutboxEventNotFoundError(NotFoundError):
    code = "OUTBOX_EVENT_NOT_FOUND"
    default_message = "No such dead event."


def _organization_exists(session: DbSession, settings: AppSettings, organization_id: UUID) -> None:
    if OrganizationService(session, settings).find_organization(organization_id) is None:
        raise OrganizationNotFoundError


# --- overview and organization health ----------------------------------------------------------


@router.get("/overview", summary="Platform health at a glance")
def get_overview(_principal: OpsRead, session: DbSession) -> OverviewRead:
    platform_paused, paused_orgs = pause_overview(session)
    return OverviewRead(
        platform_sending_paused=platform_paused,
        paused_organizations=len(paused_orgs),
        outbox=OutboxSummaryRead.model_validate(outbox_stats(session)),
        webhooks=WebhookSummaryRead.model_validate(webhook_backlog(session)),
        bulk_runs_active=dict(sorted(active_run_counts(session).items())),
        outbound_last_15_minutes=dict(sorted(recent_outbound_outcomes(session).items())),
    )


@router.get("/organizations", summary="Organizations with connection health")
def list_organization_health(
    _principal: OpsRead,
    session: DbSession,
    settings: AppSettings,
    limit: Limit = 50,
    after: Annotated[UUID | None, Query()] = None,
) -> Page[OrganizationHealthRead]:
    page = OrganizationService(session, settings).list_organizations(
        PageParams(limit=limit, after=after)
    )
    health = connection_health(session)
    _, paused_orgs = pause_overview(session)
    items = []
    for org in page.items:
        item = health.get(org.id)
        items.append(
            OrganizationHealthRead(
                id=org.id,
                name=org.name,
                slug=org.slug,
                status=org.status,
                sending_paused=org.id in paused_orgs,
                connections_by_state=dict(sorted(item.connections_by_state.items()))
                if item
                else {},
                numbers=item.numbers if item else 0,
                numbers_paused=item.numbers_paused if item else 0,
                numbers_low_quality=item.numbers_low_quality if item else 0,
            )
        )
    return Page(items=items, next_cursor=page.next_cursor)


@router.put(
    "/organizations/{organization_id}/status",
    summary="Suspend, archive or reactivate an organization",
)
def set_organization_status(  # FastAPI dependencies
    organization_id: UUID,
    body: OrganizationStatusSet,
    principal: OpsManage,
    session: DbSession,
    settings: AppSettings,
) -> OrganizationRead:
    organization = OrganizationService(session, settings).set_status(
        organization_id,
        body.status,
        reason=body.reason,
        actor=principal.audit_actor(as_platform=True),
    )
    session.commit()
    return organization


@router.get(
    "/organizations/{organization_id}/phone-numbers",
    summary="An organization's numbers, with quality and pause state",
)
def list_organization_numbers(
    organization_id: UUID, _principal: OpsRead, session: DbSession, settings: AppSettings
) -> list[PhoneNumberHealthRead]:
    _organization_exists(session, settings, organization_id)
    return [
        PhoneNumberHealthRead.model_validate(number)
        for number in organization_numbers(session, organization_id)
    ]


@router.put(
    "/organizations/{organization_id}/phone-numbers/{phone_number_id}/pause",
    summary="Kill switch: stop all sending from one number",
)
def pause_number(  # FastAPI dependencies
    organization_id: UUID,
    phone_number_id: UUID,
    body: NumberPauseSet,
    principal: PauseManage,
    session: DbSession,
    settings: AppSettings,
) -> PhoneNumberHealthRead:
    _organization_exists(session, settings, organization_id)
    number = set_number_paused(
        session,
        organization_id=organization_id,
        phone_number_id=phone_number_id,
        paused=True,
        actor=principal.audit_actor(as_platform=True),
        reason=body.reason,
    )
    session.commit()
    return PhoneNumberHealthRead.model_validate(number)


@router.delete(
    "/organizations/{organization_id}/phone-numbers/{phone_number_id}/pause",
    summary="Resume sending from one number",
)
def resume_number(  # FastAPI dependencies
    organization_id: UUID,
    phone_number_id: UUID,
    principal: PauseManage,
    session: DbSession,
    settings: AppSettings,
) -> PhoneNumberHealthRead:
    _organization_exists(session, settings, organization_id)
    number = set_number_paused(
        session,
        organization_id=organization_id,
        phone_number_id=phone_number_id,
        paused=False,
        actor=principal.audit_actor(as_platform=True),
    )
    session.commit()
    return PhoneNumberHealthRead.model_validate(number)


# --- dead background events --------------------------------------------------------------------


@router.get("/outbox-events", summary="Background events by status (default: dead)")
def list_events(  # one parameter per filter
    _principal: OpsRead,
    session: DbSession,
    event_status: Annotated[OutboxStatus, Query(alias="status")] = OutboxStatus.DEAD,
    organization_id: UUID | None = None,
    limit: Limit = 50,
    before: Before = None,
) -> Page[OutboxEventRead]:
    rows = list_outbox_events(
        session,
        status=event_status,
        limit=limit + 1,
        before=before,
        organization_id=organization_id,
    )
    items = [OutboxEventRead.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@router.post("/outbox-events/{event_id}/replay", summary="Retry a dead event from scratch")
def replay_event(event_id: UUID, principal: OpsManage, session: DbSession) -> OutboxEventRead:
    event = requeue_dead_event(session, event_id)
    if event is None:
        raise OutboxEventNotFoundError
    record_audit(
        session,
        actor=principal.audit_actor(as_platform=True),
        action="platform.outbox_event_replayed",
        organization_id=None,
        entity_type="outbox_event",
        entity_id=event.id,
        summary={"event_type": event.event_type, "organization_id": str(event.organization_id)},
    )
    session.commit()
    return OutboxEventRead.model_validate(event)


# --- webhooks that need a look -----------------------------------------------------------------


@router.get("/webhook-events", summary="Unmapped, failed and unsupported webhooks")
def list_webhooks(
    _principal: OpsRead,
    session: DbSession,
    state: WebhookProcessingState | None = None,
    limit: Limit = 50,
    before: Before = None,
) -> Page[WebhookEventRead]:
    rows = list_review_events(session, state=state, limit=limit + 1, before=before)
    items = [WebhookEventRead.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@router.post(
    "/webhook-events/{webhook_event_id}/reprocess",
    summary="Process an unmapped/failed webhook again",
)
def reprocess_webhook(
    webhook_event_id: UUID, principal: OpsManage, session: DbSession
) -> WebhookEventRead:
    event = reprocess_event(
        session, webhook_event_id, actor=principal.audit_actor(as_platform=True)
    )
    session.commit()
    return WebhookEventRead.model_validate(event)


# --- support access ----------------------------------------------------------------------------


def _grant_read(grant: SupportAccessGrant) -> SupportGrantRead:
    read = SupportGrantRead.model_validate(grant)
    read.active = grant.ended_at is None and grant.expires_at > utcnow()
    return read


@support_router.get("", summary="My support access grants (newest first)")
def list_my_grants(principal: Support, session: DbSession) -> list[SupportGrantRead]:
    return [_grant_read(grant) for grant in list_user_grants(session, principal.user_id)]


@support_router.post(
    "", status_code=status.HTTP_201_CREATED, summary="Open read-only support access"
)
def open_support_access(
    body: SupportGrantCreate, principal: Support, session: DbSession, settings: AppSettings
) -> SupportGrantRead:
    _organization_exists(session, settings, body.organization_id)
    minutes = min(
        body.minutes or settings.support_access_default_minutes,
        settings.support_access_max_minutes,
    )
    grant = open_grant(
        session,
        organization_id=body.organization_id,
        user_id=principal.user_id,
        actor=principal.audit_actor(as_platform=True),
        reason=body.reason,
        minutes=minutes,
    )
    session.commit()
    return _grant_read(grant)


@support_router.post(
    "/organizations/{organization_id}/{grant_id}/end", summary="End my support access early"
)
def end_my_grant(
    organization_id: UUID,
    grant_id: UUID,
    principal: Support,
    session: DbSession,
    settings: AppSettings,
) -> SupportGrantRead:
    _organization_exists(session, settings, organization_id)
    grant = end_grant(
        session,
        organization_id=organization_id,
        grant_id=grant_id,
        actor=principal.audit_actor(as_platform=True),
        only_user_id=principal.user_id,
    )
    session.commit()
    return _grant_read(grant)


@org_support_router.get("", summary="Who from platform support had access, and why")
def list_org_grants(access: OrgAuditRead, session: DbSession) -> list[SupportGrantRead]:
    return [
        _grant_read(grant) for grant in list_organization_grants(session, access.organization_id)
    ]


@org_support_router.post("/{grant_id}/end", summary="End a support access grant now")
def end_org_grant(grant_id: UUID, access: OrgAdmin, session: DbSession) -> SupportGrantRead:
    grant = end_grant(
        session,
        organization_id=access.organization_id,
        grant_id=grant_id,
        actor=access.audit_actor,
    )
    session.commit()
    return _grant_read(grant)
