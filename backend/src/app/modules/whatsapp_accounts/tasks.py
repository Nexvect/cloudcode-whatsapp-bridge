"""Celery entry points. Thin: build dependencies, open a transaction, call the pipeline."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from celery import shared_task

from app.db.session import unit_of_work
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.meta import MetaTransientError, get_meta_client
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.redis import get_redis
from app.infrastructure.tasks import AppTask
from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.models import ConnectionState
from app.modules.whatsapp_accounts.pipeline import (
    OnboardingPipeline,
    active_messaging_accounts,
    connections_in_states,
    sync_account_templates,
)

RUN_ONBOARDING = "whatsapp_accounts.run_onboarding"
CLEANUP_DISCONNECTED = "whatsapp_accounts.cleanup_disconnected"
SYNC_TEMPLATES = "whatsapp_accounts.sync_templates"
SYNC_ALL_TEMPLATES = "whatsapp_accounts.sync_all_templates"
CHECK_CONNECTION_HEALTH = "whatsapp_accounts.check_connection_health"


def _pipeline(session: Any, organization_id: UUID) -> OnboardingPipeline:
    return OnboardingPipeline(
        session,
        organization_id=organization_id,
        client=get_meta_client(),
        vault=CredentialVault(get_secret_box()),
        redis=get_redis(),
    )


@shared_task(name=RUN_ONBOARDING, base=AppTask, bind=True)
def run_onboarding_task(self: AppTask, *, envelope: dict[str, Any]) -> str | None:
    """Handles both "code received" and "revalidation requested". No processed-event marker:
    the state machine IS the idempotency (a finished step is never run again)."""
    event = EventEnvelope.from_message(envelope)
    organization_id = event.organization_id
    if organization_id is None:
        return None
    connection_id = UUID(event.payload["connection_id"])
    try:
        with unit_of_work() as session:
            state = _pipeline(session, organization_id).advance(connection_id)
    except MetaTransientError as exc:
        if self.request.retries >= self.max_retries:
            with unit_of_work() as session:
                _pipeline(session, organization_id).give_up(connection_id, exc)
        raise
    return state.value if state else None


@shared_task(name=CLEANUP_DISCONNECTED, base=AppTask)
def cleanup_disconnected_task(*, envelope: dict[str, Any]) -> None:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return
    with unit_of_work() as session:
        _pipeline(session, event.organization_id).cleanup_disconnected(
            UUID(event.payload["connection_id"]), list(event.payload.get("meta_waba_ids") or [])
        )


@shared_task(name=SYNC_TEMPLATES, base=AppTask)
def sync_templates_task(*, envelope: dict[str, Any]) -> int:
    event = EventEnvelope.from_message(envelope)
    if event.organization_id is None:
        return 0
    with unit_of_work() as session:
        return sync_account_templates(
            session,
            organization_id=event.organization_id,
            messaging_account_id=UUID(event.payload["messaging_account_id"]),
            client=get_meta_client(),
            vault=CredentialVault(get_secret_box()),
        )


@shared_task(name=SYNC_ALL_TEMPLATES, base=AppTask)
def sync_all_templates_task() -> int:
    """Scheduled. One transaction per account: one failing account does not stop the rest."""
    with unit_of_work() as session:
        accounts = active_messaging_accounts(session)
    total = 0
    for organization_id, account_id in accounts:
        try:
            with unit_of_work() as session:
                total += sync_account_templates(
                    session,
                    organization_id=organization_id,
                    messaging_account_id=account_id,
                    client=get_meta_client(),
                    vault=CredentialVault(get_secret_box()),
                )
        except MetaTransientError:
            continue  # the next scheduled run tries again
    return total


@shared_task(name=CHECK_CONNECTION_HEALTH, base=AppTask)
def check_connection_health_task() -> int:
    with unit_of_work() as session:
        connections = connections_in_states(session, {ConnectionState.ACTIVE})
    for organization_id, connection_id in connections:
        try:
            with unit_of_work() as session:
                _pipeline(session, organization_id).health_check(connection_id)
        except MetaTransientError:
            continue
    return len(connections)
