"""Turning other modules' outbox events into notifications, and sending notification emails.

Each handler runs at most once per event (``mark_event_processed``), works for one tenant
(``bind_tenant``) and only ever notifies ACTIVE members of that organization, so a payload
naming someone from another organization, or someone who left, notifies nobody.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.tenancy import bind_tenant
from app.infrastructure.email import EmailMessage, EmailSender
from app.infrastructure.outbox import EventEnvelope, mark_event_processed
from app.modules.identity import Permission, active_members, members_with_permission, user_summaries
from app.modules.notifications.models import NotificationKind
from app.modules.notifications.service import NotificationDraft, deliver, preferences_for
from app.modules.teams import team_member_ids

ON_CONVERSATION_ASSIGNED = "notifications.on_conversation_assigned"
ON_AUTOMATION_NOTIFY = "notifications.on_automation_notify"
ON_BULK_RUN_AUTO_PAUSED = "notifications.on_bulk_run_auto_paused"
ON_CONNECTION_NEEDS_ATTENTION = "notifications.on_connection_needs_attention"
SEND_NOTIFICATION_EMAIL = "notifications.send_email"


def _uuids(values: Iterable[object]) -> set[UUID]:
    found: set[UUID] = set()
    for value in values:
        try:
            found.add(UUID(str(value)))
        except ValueError:
            continue
    return found


def _start(session: Session, envelope: EventEnvelope, handler: str) -> UUID | None:
    """The tenant to work for, or None if there is nothing to do (duplicate or no tenant)."""
    if envelope.organization_id is None:
        return None
    if not mark_event_processed(session, event_id=envelope.event_id, handler=handler):
        return None
    bind_tenant(session, envelope.organization_id)
    return envelope.organization_id


def _active(session: Session, organization_id: UUID, user_ids: Iterable[UUID]) -> set[UUID]:
    return set(active_members(session, organization_id, user_ids=user_ids))


def on_conversation_assigned(session: Session, envelope: EventEnvelope) -> int:
    organization_id = _start(session, envelope, ON_CONVERSATION_ASSIGNED)
    if organization_id is None:
        return 0
    payload = envelope.payload
    recipients = _active(session, organization_id, _uuids([payload.get("assignee_user_id")]))
    actor_ids = _uuids([payload.get("actor_user_id")] if payload.get("actor_user_id") else [])
    actor = next(iter(user_summaries(session, actor_ids).values()), None)
    conversation_id = UUID(str(payload["conversation_id"]))
    draft = NotificationDraft(
        kind=NotificationKind.CONVERSATION_ASSIGNED,
        title="A conversation was assigned to you",
        body=f"Assigned by {actor.full_name}." if actor else "Assigned by an automation.",
        link=f"/inbox/?id={conversation_id}",
        entity_type="conversation",
        entity_id=conversation_id,
    )
    return len(deliver(session, organization_id, recipients, draft))


def on_automation_notify(session: Session, envelope: EventEnvelope) -> int:
    organization_id = _start(session, envelope, ON_AUTOMATION_NOTIFY)
    if organization_id is None:
        return 0
    payload = envelope.payload
    wanted = _uuids(payload.get("user_ids") or [])
    wanted |= team_member_ids(session, organization_id, _uuids(payload.get("team_ids") or []))
    recipients = _active(session, organization_id, wanted)
    conversation_id = _uuids([payload.get("conversation_id")])
    target = next(iter(conversation_id), None)
    draft = NotificationDraft(
        kind=NotificationKind.AUTOMATION_NOTIFY,
        title="An automation asked for your attention",
        body=str(payload.get("message") or "")[:1_000] or None,
        link=f"/inbox/?id={target}" if target else None,
        entity_type="conversation" if target else None,
        entity_id=target,
    )
    return len(deliver(session, organization_id, recipients, draft))


def on_bulk_run_auto_paused(session: Session, envelope: EventEnvelope) -> int:
    organization_id = _start(session, envelope, ON_BULK_RUN_AUTO_PAUSED)
    if organization_id is None:
        return 0
    payload = envelope.payload
    recipients = members_with_permission(session, organization_id, Permission.BULK_MANAGE)
    run_id = UUID(str(payload["run_id"]))
    reason = str(payload.get("reason") or "a safety check")
    draft = NotificationDraft(
        kind=NotificationKind.BULK_RUN_AUTO_PAUSED,
        title="A bulk run was paused automatically",
        body=f"Reason: {reason}. Resume it from the run page once the cause is fixed.",
        link=f"/bulk-messaging/run/?id={run_id}",
        entity_type="bulk_run",
        entity_id=run_id,
    )
    return len(deliver(session, organization_id, recipients, draft))


def on_connection_needs_attention(session: Session, envelope: EventEnvelope) -> int:
    organization_id = _start(session, envelope, ON_CONNECTION_NEEDS_ATTENTION)
    if organization_id is None:
        return 0
    payload = envelope.payload
    recipients = members_with_permission(session, organization_id, Permission.META_ACCOUNTS_MANAGE)
    state = str(payload.get("state") or "action_required").replace("_", " ")
    code = payload.get("error_code")
    connection_id = UUID(str(payload["connection_id"]))
    draft = NotificationDraft(
        kind=NotificationKind.CONNECTION_NEEDS_ATTENTION,
        title="Your WhatsApp connection needs attention",
        body=f"The connection is now {state}" + (f" ({code})." if code else "."),
        link="/settings/whatsapp/",
        entity_type="meta_connection",
        entity_id=connection_id,
    )
    return len(deliver(session, organization_id, recipients, draft))


def send_notification_email(
    session: Session, envelope: EventEnvelope, *, settings: Settings, sender: EmailSender
) -> bool:
    """Send one notification email, if the person is still an active member who wants it."""
    organization_id = _start(session, envelope, SEND_NOTIFICATION_EMAIL)
    if organization_id is None:
        return False
    payload = envelope.payload
    user_id = UUID(str(payload["user_id"]))
    kind = NotificationKind(payload["kind"])
    if not _active(session, organization_id, [user_id]):
        return False
    if not preferences_for(session, organization_id, [user_id], kind)[user_id].email:
        return False  # turned off after the notification was created
    user = user_summaries(session, [user_id]).get(user_id)
    if user is None:
        return False
    link = payload.get("link")
    lines = [f"Hello {user.full_name},", "", str(payload["title"])]
    if payload.get("body"):
        lines += ["", str(payload["body"])]
    if link:
        lines += ["", f"Open: {settings.frontend_base_url}{link}"]
    lines += ["", "You can change which emails you get under Notifications in the dashboard."]
    sender.send(
        EmailMessage(
            to=user.email, subject=f"CloudCode: {payload['title']}", text_body="\n".join(lines)
        )
    )
    return True
