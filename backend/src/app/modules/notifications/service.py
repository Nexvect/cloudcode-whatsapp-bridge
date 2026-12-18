"""Creating, reading and marking notifications, and each person's preferences.

``deliver`` is the one way in: it honours preferences, writes the in-app rows, tells the
browser through a personal real-time hint and queues an email (as an outbox event, so the
email is sent by a worker after the commit, and only once).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.infrastructure.outbox import add_event
from app.infrastructure.realtime import Hint, queue_hint
from app.modules.notifications.events import EMAIL_REQUESTED
from app.modules.notifications.models import (
    DEFAULT_EMAIL_KINDS,
    Notification,
    NotificationKind,
    NotificationPreference,
)

HINT_TYPE = "notification.created"


@dataclass(frozen=True, slots=True)
class Preference:
    kind: NotificationKind
    in_app: bool
    email: bool


@dataclass(frozen=True, slots=True)
class NotificationDraft:
    kind: NotificationKind
    title: str
    body: str | None = None
    link: str | None = None
    entity_type: str | None = None
    entity_id: UUID | None = None


def default_preference(kind: NotificationKind) -> Preference:
    return Preference(kind=kind, in_app=True, email=kind in DEFAULT_EMAIL_KINDS)


def preferences_for(
    session: Session, organization_id: UUID, user_ids: Iterable[UUID], kind: NotificationKind
) -> dict[UUID, Preference]:
    ids = list(set(user_ids))
    chosen = {
        row.user_id: Preference(kind=kind, in_app=row.in_app, email=row.email)
        for row in session.scalars(
            select(NotificationPreference).where(
                NotificationPreference.organization_id == organization_id,
                NotificationPreference.kind == kind,
                NotificationPreference.user_id.in_(ids),
            )
        )
    }
    return {user_id: chosen.get(user_id, default_preference(kind)) for user_id in ids}


def deliver(
    session: Session, organization_id: UUID, user_ids: Iterable[UUID], draft: NotificationDraft
) -> list[Notification]:
    """Notify each person (already checked to be an active member). Needs the tenant bound."""
    created: list[Notification] = []
    preferences = preferences_for(session, organization_id, user_ids, draft.kind)
    for user_id, preference in sorted(preferences.items()):
        if preference.in_app:
            row = Notification(
                organization_id=organization_id,
                user_id=user_id,
                kind=draft.kind,
                title=draft.title[:200],
                body=draft.body,
                link=draft.link,
                entity_type=draft.entity_type,
                entity_id=draft.entity_id,
            )
            session.add(row)
            created.append(row)
        if preference.email:
            add_event(
                session,
                event_type=EMAIL_REQUESTED,
                aggregate_type="user",
                aggregate_id=user_id,
                organization_id=organization_id,
                payload={
                    "user_id": str(user_id),
                    "kind": draft.kind.value,
                    "title": draft.title[:200],
                    "body": draft.body,
                    "link": draft.link,
                },
            )
    session.flush()
    for row in created:
        queue_hint(
            session,
            Hint(
                organization_id=organization_id,
                type=HINT_TYPE,
                entity_id=row.id,
                user_ids=frozenset({row.user_id}),
                personal=True,
            ),
        )
    return created


# --- reading and marking ----------------------------------------------------------------------


def list_notifications(
    session: Session,
    organization_id: UUID,
    user_id: UUID,
    *,
    limit: int,
    before: UUID | None = None,
    unread_only: bool = False,
) -> Sequence[Notification]:
    query = (
        select(Notification)
        .where(Notification.organization_id == organization_id, Notification.user_id == user_id)
        .order_by(Notification.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(Notification.id < before)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    return session.scalars(query).all()


def unread_count(session: Session, organization_id: UUID, user_id: UUID) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.organization_id == organization_id,
                Notification.user_id == user_id,
                Notification.read_at.is_(None),
            )
        )
        or 0
    )


def mark_read(
    session: Session, organization_id: UUID, user_id: UUID, notification_id: UUID
) -> Notification | None:
    row = session.scalar(
        select(Notification).where(
            Notification.organization_id == organization_id,
            Notification.user_id == user_id,
            Notification.id == notification_id,
        )
    )
    if row is not None and row.read_at is None:
        row.read_at = utcnow()
    return row


def mark_all_read(session: Session, organization_id: UUID, user_id: UUID) -> int:
    result = session.execute(
        update(Notification)
        .where(
            Notification.organization_id == organization_id,
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=utcnow())
    )
    return int(getattr(result, "rowcount", 0) or 0)


def get_preferences(session: Session, organization_id: UUID, user_id: UUID) -> list[Preference]:
    return [
        preferences_for(session, organization_id, [user_id], kind)[user_id]
        for kind in NotificationKind
    ]


def set_preferences(
    session: Session, organization_id: UUID, user_id: UUID, preferences: Iterable[Preference]
) -> list[Preference]:
    for preference in preferences:
        row = session.scalar(
            select(NotificationPreference).where(
                NotificationPreference.organization_id == organization_id,
                NotificationPreference.user_id == user_id,
                NotificationPreference.kind == preference.kind,
            )
        )
        if row is None:
            row = NotificationPreference(
                organization_id=organization_id, user_id=user_id, kind=preference.kind
            )
            session.add(row)
        row.in_app = preference.in_app
        row.email = preference.email
    session.flush()
    return get_preferences(session, organization_id, user_id)
