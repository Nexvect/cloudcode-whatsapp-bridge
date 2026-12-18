"""``GET /organizations/{id}/audit-events``: the organization's audit trail, newest first,
and a CSV export of it. ``GET /platform/audit-events``: the same search across organizations,
for platform staff with ``platform.audit.read``; exporting it is itself audited."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict

from app.core.pagination import MAX_PAGE_SIZE, Page
from app.db.tenancy import platform_scope
from app.infrastructure.audit import (
    AuditActorType,
    audit_events_csv,
    list_audit_events,
    record_audit,
)
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.modules.identity import (
    OrgAccess,
    Permission,
    PlatformPermission,
    Principal,
    require_org_access,
    require_platform_permission,
)

router = APIRouter(prefix="/organizations/{organization_id}/audit-events", tags=["audit"])
platform_router = APIRouter(prefix="/platform/audit-events", tags=["platform-operations"])

AuditRead = Annotated[OrgAccess, Depends(require_org_access(Permission.AUDIT_READ))]
ActionFilter = Annotated[
    str | None, Query(max_length=100, description="Exact action, or a prefix ending in *")
]
SinceFilter = Annotated[datetime | None, Query(description="Only events at or after this time")]
UntilFilter = Annotated[datetime | None, Query(description="Only events before this time")]
AuditSearch = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.AUDIT_READ))
]


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID | None
    occurred_at: datetime
    actor_type: AuditActorType
    actor_user_id: UUID | None
    action: str
    entity_type: str | None
    entity_id: str | None
    summary: dict[str, Any]
    ip_address: str | None
    request_id: str | None


@router.get("", summary="List audit events (newest first)")
def list_events(  # one parameter per filter
    access: AuditRead,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    before: Annotated[
        UUID | None, Query(description="Cursor: next_cursor of the previous page")
    ] = None,
    action: ActionFilter = None,
    actor_user_id: UUID | None = None,
    entity_type: Annotated[str | None, Query(max_length=50)] = None,
    since: SinceFilter = None,
    until: UntilFilter = None,
) -> Page[AuditEventRead]:
    rows = list_audit_events(
        session,
        organization_id=access.organization_id,
        limit=limit + 1,
        before=before,
        action=action,
        actor_user_id=actor_user_id,
        entity_type=entity_type,
        since=since,
        until=until,
    )
    items = [AuditEventRead.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@router.get(
    "/export",
    summary="Download audit events as CSV (newest first, capped)",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_events(  # one parameter per filter
    access: AuditRead,
    session: DbSession,
    settings: AppSettings,
    action: ActionFilter = None,
    actor_user_id: UUID | None = None,
    entity_type: Annotated[str | None, Query(max_length=50)] = None,
    since: SinceFilter = None,
    until: UntilFilter = None,
) -> Response:
    rows = list_audit_events(
        session,
        organization_id=access.organization_id,
        limit=settings.audit_export_max_rows,
        action=action,
        actor_user_id=actor_user_id,
        entity_type=entity_type,
        since=since,
        until=until,
    )
    body = audit_events_csv(rows)
    # Exporting the trail is itself recorded (after reading, so it is not in its own file).
    record_audit(
        session,
        actor=access.audit_actor,
        action="audit.exported",
        organization_id=access.organization_id,
        summary={"rows": len(rows), "action": action, "entity_type": entity_type},
    )
    session.commit()
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="audit-events.csv"'},
    )


# --- audit across organizations ----------------------------------------------------------------


@platform_router.get("", summary="Search the audit trail across organizations")
def search_audit(  # one parameter per filter
    _principal: AuditSearch,
    session: DbSession,
    organization_id: UUID | None = None,
    action: ActionFilter = None,
    actor_user_id: UUID | None = None,
    entity_type: Annotated[str | None, Query(max_length=50)] = None,
    since: SinceFilter = None,
    until: UntilFilter = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    before: Annotated[
        UUID | None, Query(description="Cursor: next_cursor of the previous page")
    ] = None,
) -> Page[AuditEventRead]:
    with platform_scope(session):
        rows = list_audit_events(
            session,
            organization_id=organization_id,
            all_organizations=True,
            limit=limit + 1,
            before=before,
            action=action,
            actor_user_id=actor_user_id,
            entity_type=entity_type,
            since=since,
            until=until,
        )
    items = [AuditEventRead.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@platform_router.get(
    "/export",
    summary="Download a cross-organization audit search as CSV (capped)",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def export_audit(  # one parameter per filter
    principal: AuditSearch,
    session: DbSession,
    settings: AppSettings,
    organization_id: UUID | None = None,
    action: ActionFilter = None,
    actor_user_id: UUID | None = None,
    entity_type: Annotated[str | None, Query(max_length=50)] = None,
    since: SinceFilter = None,
    until: UntilFilter = None,
) -> Response:
    with platform_scope(session):
        rows = list_audit_events(
            session,
            organization_id=organization_id,
            all_organizations=True,
            limit=settings.audit_export_max_rows,
            action=action,
            actor_user_id=actor_user_id,
            entity_type=entity_type,
            since=since,
            until=until,
        )
    body = audit_events_csv(rows)
    record_audit(
        session,
        actor=principal.audit_actor(as_platform=True),
        action="platform.audit_exported",
        organization_id=None,
        summary={
            "rows": len(rows),
            "organization_id": str(organization_id) if organization_id else None,
            "action": action,
        },
    )
    session.commit()
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="platform-audit-events.csv"'},
    )
