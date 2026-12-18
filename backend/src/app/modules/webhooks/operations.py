"""Platform operations on stored webhooks: list the ones that need a look, and reprocess one.

Webhook rows are platform data (no RLS): they arrive before we know the tenant. Callers are
platform staff checked by the route. Payloads are never listed here, only metadata.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.core.time import utcnow
from app.infrastructure import outbox
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.webhooks.events import WEBHOOK_RECEIVED
from app.modules.webhooks.models import WebhookEvent, WebhookProcessingState

NEEDS_REVIEW = (
    WebhookProcessingState.UNMAPPED,
    WebhookProcessingState.FAILED,
    WebhookProcessingState.UNSUPPORTED,
)


class WebhookEventNotFoundError(NotFoundError):
    code = "WEBHOOK_EVENT_NOT_FOUND"
    default_message = "No such webhook event."


class WebhookEventNotReprocessableError(ConflictError):
    code = "WEBHOOK_EVENT_NOT_REPROCESSABLE"
    default_message = "Only unmapped or failed webhook events can be reprocessed."


@dataclass(frozen=True, slots=True)
class WebhookBacklog:
    waiting: int
    oldest_waiting_seconds: float | None
    by_state_last_day: dict[str, int]


def list_review_events(
    session: Session,
    *,
    state: WebhookProcessingState | None,
    limit: int,
    before: UUID | None = None,
) -> Sequence[WebhookEvent]:
    states = (state,) if state is not None else NEEDS_REVIEW
    query = (
        select(WebhookEvent)
        .where(WebhookEvent.processing_state.in_(states))
        .order_by(WebhookEvent.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(WebhookEvent.id < before)
    return session.scalars(query).all()


def reprocess_event(session: Session, event_id: UUID, *, actor: AuditActor) -> WebhookEvent:
    """Put an unmapped or failed webhook back in the queue (e.g. after the number was
    connected, or a bug was fixed). Processing is idempotent, so this is safe to repeat."""
    event = session.scalar(
        select(WebhookEvent).where(WebhookEvent.id == event_id).with_for_update()
    )
    if event is None:
        raise WebhookEventNotFoundError
    if event.processing_state not in (
        WebhookProcessingState.UNMAPPED,
        WebhookProcessingState.FAILED,
    ):
        raise WebhookEventNotReprocessableError
    previous = event.processing_state
    event.processing_state = WebhookProcessingState.RECEIVED
    event.error_code = None
    event.processed_at = None
    outbox.add_event(
        session,
        event_type=WEBHOOK_RECEIVED,
        aggregate_type="webhook_event",
        aggregate_id=event.id,
        payload={"webhook_event_id": str(event.id)},
    )
    record_audit(
        session,
        actor=actor,
        action="platform.webhook_event_reprocessed",
        organization_id=None,
        entity_type="webhook_event",
        entity_id=event.id,
        summary={"field": event.field, "previous_state": previous.value},
    )
    return event


def webhook_backlog(session: Session) -> WebhookBacklog:
    waiting, oldest = session.execute(
        select(func.count(), func.min(WebhookEvent.received_at)).where(
            WebhookEvent.processing_state == WebhookProcessingState.RECEIVED
        )
    ).one()
    since: datetime = utcnow() - timedelta(days=1)
    by_state = {
        state.value: count
        for state, count in session.execute(
            select(WebhookEvent.processing_state, func.count())
            .where(WebhookEvent.received_at >= since)
            .group_by(WebhookEvent.processing_state)
        )
    }
    return WebhookBacklog(
        waiting=int(waiting or 0),
        oldest_waiting_seconds=(utcnow() - oldest).total_seconds() if oldest else None,
        by_state_last_day=dict(sorted(by_state.items())),
    )
