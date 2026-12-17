"""``GET /organizations/{id}/audit-events``: the organization's audit trail, newest first."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.core.pagination import MAX_PAGE_SIZE, Page
from app.infrastructure.audit import AuditActorType, list_audit_events
from app.infrastructure.web.dependencies import DbSession
from app.modules.identity import OrgAccess, Permission, require_org_access

router = APIRouter(prefix="/organizations/{organization_id}/audit-events", tags=["audit"])

AuditRead = Annotated[OrgAccess, Depends(require_org_access(Permission.AUDIT_READ))]


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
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
def list_events(
    access: AuditRead,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    before: Annotated[
        UUID | None, Query(description="Cursor: next_cursor of the previous page")
    ] = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
    actor_user_id: UUID | None = None,
) -> Page[AuditEventRead]:
    rows = list_audit_events(
        session,
        organization_id=access.organization_id,
        limit=limit + 1,
        before=before,
        action=action,
        actor_user_id=actor_user_id,
    )
    items = [AuditEventRead.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next_cursor=items[-1].id if len(rows) > limit else None)
