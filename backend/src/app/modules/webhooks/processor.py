"""Turns one stored webhook change into domain updates (runs in the ``webhooks`` worker).

The tenant comes from OUR registry (``locate_phone_number`` / ``locate_messaging_account``),
never from the payload. Each change row is processed once: the row is locked and skipped
unless it is still RECEIVED.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.modules.messaging import (
    IncomingMessage,
    IncomingStatus,
    apply_status,
    record_echo,
    record_inbound,
)
from app.modules.webhooks import normalizer
from app.modules.webhooks.models import WebhookEvent, WebhookProcessingState
from app.modules.whatsapp_accounts import (
    PhoneLocation,
    apply_phone_quality_update,
    apply_template_status_update,
    locate_messaging_account,
    locate_phone_by_display_number,
    locate_phone_number,
    mark_history_sync_completed,
    record_webhook_seen,
)

logger = get_logger(__name__)


def _lock(session: Session, webhook_event_id: UUID) -> WebhookEvent | None:
    with platform_scope(session):
        return session.scalars(
            select(WebhookEvent)
            .where(WebhookEvent.id == webhook_event_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one_or_none()


def _finish(
    event: WebhookEvent, state: WebhookProcessingState, error_code: str | None = None
) -> WebhookProcessingState:
    event.processing_state = state
    event.error_code = error_code
    event.processed_at = utcnow()
    return state


def process_webhook_event(session: Session, webhook_event_id: UUID) -> WebhookProcessingState:
    """Process one change. Raises ``StatusTargetNotFoundError`` (retryable) when a status
    arrives before its message is stored; the caller retries, then calls ``mark_failed``."""
    event = _lock(session, webhook_event_id)
    if event is None:
        return WebhookProcessingState.FAILED
    if event.processing_state is not WebhookProcessingState.RECEIVED:
        return event.processing_state
    event.attempts += 1

    change = normalizer.normalize(event.field, (event.payload or {}).get("value"))
    if not change.supported:
        logger.info("webhooks.unsupported_field", field=event.field)
        return _finish(event, WebhookProcessingState.UNSUPPORTED)

    if event.field in normalizer.PHONE_FIELDS:
        phone_id = change.meta_phone_number_id or event.meta_phone_number_id
        phone = (
            locate_phone_number(
                session, meta_phone_number_id=phone_id, meta_waba_id=event.meta_waba_id
            )
            if phone_id
            else None
        )
        if phone is None:
            logger.warning("webhooks.unmapped_phone_number", field=event.field)
            return _finish(event, WebhookProcessingState.UNMAPPED)
        event.organization_id = phone.organization_id
        bind_tenant(session, phone.organization_id)
        record_webhook_seen(session, phone.organization_id, phone.messaging_account_id)
        _apply_phone_change(session, event, phone, change)
        return _finish(event, WebhookProcessingState.PROCESSED)

    return _process_account_change(session, event, change)


def _apply_phone_change(
    session: Session,
    event: WebhookEvent,
    phone: PhoneLocation,
    change: normalizer.NormalizedChange,
) -> None:
    org = phone.organization_id
    for message in change.inbound:
        record_inbound(
            session,
            org,
            phone.phone_number_id,
            IncomingMessage(
                wamid=message.wamid,
                wa_id=message.wa_id,
                bsuid=message.bsuid,
                profile_name=message.profile_name,
                occurred_at=message.occurred_at,
                message_type=message.message_type,
                content=message.content,
                preview=normalizer.preview_text(message.message_type, message.content),
                reply_to_wamid=message.reply_to_wamid,
                from_history=message.from_history,
            ),
        )
    for echo in change.echoes:
        record_echo(
            session,
            org,
            phone.phone_number_id,
            IncomingMessage(
                wamid=echo.wamid,
                wa_id=echo.wa_id,
                bsuid=echo.bsuid,
                profile_name=None,
                occurred_at=echo.occurred_at,
                message_type=echo.message_type,
                content=echo.content,
                preview=normalizer.preview_text(echo.message_type, echo.content),
                from_history=echo.from_history,
            ),
        )
    for status in change.statuses:
        apply_status(
            session,
            org,
            IncomingStatus(
                wamid=status.wamid,
                status=status.status,
                occurred_at=status.occurred_at,
                callback_data=status.callback_data,
                errors=status.errors,
            ),
            webhook_event_id=event.id,
        )
    if change.history_progress is not None and change.history_progress >= 100:  # noqa: PLR2004
        mark_history_sync_completed(session, org, phone.phone_number_id)


def _process_account_change(
    session: Session, event: WebhookEvent, change: normalizer.NormalizedChange
) -> WebhookProcessingState:
    """WABA-level fields: template status, number quality, account updates."""
    if not event.meta_waba_id:
        return _finish(event, WebhookProcessingState.UNMAPPED)
    account = locate_messaging_account(session, meta_waba_id=event.meta_waba_id)
    if account is None:
        logger.warning("webhooks.unmapped_account", field=event.field)
        return _finish(event, WebhookProcessingState.UNMAPPED)
    org = account.organization_id
    event.organization_id = org
    bind_tenant(session, org)
    record_webhook_seen(session, org, account.messaging_account_id)

    if change.template_status is not None:
        apply_template_status_update(
            session,
            org,
            account.messaging_account_id,
            meta_template_id=change.template_status.meta_template_id,
            status=change.template_status.status,
        )
    if change.phone_quality is not None:
        phone = locate_phone_by_display_number(
            session,
            meta_waba_id=event.meta_waba_id,
            display_phone_number=change.phone_quality.display_phone_number,
        )
        if phone is None:
            return _finish(event, WebhookProcessingState.UNMAPPED)
        apply_phone_quality_update(
            session,
            org,
            phone.phone_number_id,
            quality_rating=change.phone_quality.quality_rating,
            messaging_limit_tier=change.phone_quality.messaging_limit_tier,
        )
    # account_update: stored and marked processed; acting on bans/restrictions is Phase 9.
    return _finish(event, WebhookProcessingState.PROCESSED)


def mark_failed(session: Session, webhook_event_id: UUID, error_code: str) -> None:
    event = _lock(session, webhook_event_id)
    if event is not None and event.processing_state is WebhookProcessingState.RECEIVED:
        _finish(event, WebhookProcessingState.FAILED, error_code[:64])
