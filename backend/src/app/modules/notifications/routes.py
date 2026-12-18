"""``/organizations/{id}/notifications``: the caller's own notifications and preferences.

Everyone sees only their own rows: every query filters by the caller's user id as well as by
the organization (and RLS limits it to the organization).
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.errors import NotFoundError
from app.core.pagination import MAX_PAGE_SIZE, Page
from app.infrastructure.web.dependencies import DbSession
from app.modules.identity import OrgAccess, Permission, require_org_access
from app.modules.notifications import service
from app.modules.notifications.schemas import (
    MarkedReadRead,
    NotificationPreferenceRead,
    NotificationPreferencesUpdate,
    NotificationRead,
    UnreadCountRead,
)

router = APIRouter(prefix="/organizations/{organization_id}/notifications", tags=["notifications"])

Member = Annotated[OrgAccess, Depends(require_org_access(Permission.ORGANIZATION_READ))]


class NotificationNotFoundError(NotFoundError):
    code = "NOTIFICATION_NOT_FOUND"
    default_message = "No such notification."


@router.get("", summary="List my notifications (newest first)")
def list_notifications(
    access: Member,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 30,
    before: Annotated[UUID | None, Query(description="next_cursor of the previous page")] = None,
    unread: Annotated[bool, Query(description="Only unread notifications")] = False,
) -> Page[NotificationRead]:
    rows = service.list_notifications(
        session,
        access.organization_id,
        access.principal.user_id,
        limit=limit + 1,
        before=before,
        unread_only=unread,
    )
    items = [NotificationRead.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next_cursor=items[-1].id if len(rows) > limit else None)


@router.get("/unread-count", summary="How many of my notifications are unread")
def get_unread_count(access: Member, session: DbSession) -> UnreadCountRead:
    return UnreadCountRead(
        unread=service.unread_count(session, access.organization_id, access.principal.user_id)
    )


@router.post("/read-all", summary="Mark all my notifications read")
def mark_all_read(access: Member, session: DbSession) -> MarkedReadRead:
    marked = service.mark_all_read(session, access.organization_id, access.principal.user_id)
    session.commit()
    return MarkedReadRead(marked=marked)


@router.post("/{notification_id}/read", summary="Mark one of my notifications read")
def mark_read(notification_id: UUID, access: Member, session: DbSession) -> NotificationRead:
    row = service.mark_read(
        session, access.organization_id, access.principal.user_id, notification_id
    )
    if row is None:
        raise NotificationNotFoundError
    session.commit()
    return NotificationRead.model_validate(row)


@router.get("/preferences", summary="My notification preferences, one per kind")
def get_preferences(access: Member, session: DbSession) -> list[NotificationPreferenceRead]:
    return [
        NotificationPreferenceRead.model_validate(pref, from_attributes=True)
        for pref in service.get_preferences(
            session, access.organization_id, access.principal.user_id
        )
    ]


@router.put("/preferences", summary="Change my notification preferences")
def set_preferences(
    body: NotificationPreferencesUpdate, access: Member, session: DbSession
) -> list[NotificationPreferenceRead]:
    saved = service.set_preferences(
        session,
        access.organization_id,
        access.principal.user_id,
        [
            service.Preference(kind=item.kind, in_app=item.in_app, email=item.email)
            for item in body.preferences
        ],
    )
    session.commit()
    return [NotificationPreferenceRead.model_validate(pref, from_attributes=True) for pref in saved]
