"""Celery entry points for identity. Thin: open a transaction, call the real function."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from celery import shared_task

from app.core.config import get_settings
from app.core.time import utcnow
from app.db.session import unit_of_work
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.email import get_email_sender
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.tasks import AppTask
from app.modules.identity.emails import (
    SEND_INVITATION_EMAIL,
    SEND_PASSWORD_RESET_EMAIL,
    send_invitation_email,
    send_password_reset_email,
)
from app.modules.identity.repository import AuthSessionRepository

PURGE_EXPIRED_SESSIONS = "identity.purge_expired_sessions"


@shared_task(name=SEND_INVITATION_EMAIL, base=AppTask)
def send_invitation_email_task(*, envelope: dict[str, Any]) -> bool:
    with unit_of_work() as session:
        return send_invitation_email(
            session,
            EventEnvelope.from_message(envelope),
            settings=get_settings(),
            secret_box=get_secret_box(),
            sender=get_email_sender(),
        )


@shared_task(name=SEND_PASSWORD_RESET_EMAIL, base=AppTask)
def send_password_reset_email_task(*, envelope: dict[str, Any]) -> bool:
    with unit_of_work() as session:
        return send_password_reset_email(
            session,
            EventEnvelope.from_message(envelope),
            settings=get_settings(),
            secret_box=get_secret_box(),
            sender=get_email_sender(),
        )


@shared_task(name=PURGE_EXPIRED_SESSIONS, base=AppTask)
def purge_expired_sessions_task() -> int:
    """Expired refresh tokens are useless: delete them a day after expiry."""
    with unit_of_work() as session:
        return AuthSessionRepository(session).delete_expired(utcnow() - timedelta(days=1))
