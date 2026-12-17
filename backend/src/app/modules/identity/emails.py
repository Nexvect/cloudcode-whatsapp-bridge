"""Building and sending identity emails (called from Celery tasks, never from requests).

The one-time token goes in the URL FRAGMENT (``#token=...``), not the query string. Browsers
never send the fragment to any server: it stays out of access logs, proxies and the
``Referer`` header sent to third-party scripts or images on the page.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.infrastructure.crypto import SecretBox
from app.infrastructure.email import EmailMessage, EmailSender
from app.infrastructure.outbox import EventEnvelope, mark_event_processed
from app.modules.identity.repository import UserRepository
from app.modules.organizations import OrganizationService

SEND_INVITATION_EMAIL = "identity.send_invitation_email"
SEND_PASSWORD_RESET_EMAIL = "identity.send_password_reset_email"  # noqa: S105  # task name


def send_invitation_email(
    session: Session,
    envelope: EventEnvelope,
    *,
    settings: Settings,
    secret_box: SecretBox,
    sender: EmailSender,
) -> bool:
    if not mark_event_processed(session, event_id=envelope.event_id, handler=SEND_INVITATION_EMAIL):
        return False  # duplicate delivery: this email was already sent
    payload = envelope.payload
    user = UserRepository(session).get(UUID(payload["user_id"]))
    organization = OrganizationService(session, settings).find_organization(
        UUID(payload["organization_id"])
    )
    if user is None or organization is None:
        return False
    token = secret_box.decrypt(payload["token_ciphertext"])
    link = f"{settings.frontend_base_url}/accept-invitation/#token={token}"
    hours = settings.auth_invitation_ttl_seconds // 3600
    sender.send(
        EmailMessage(
            to=user.email,
            subject=f"You are invited to {organization.name} on CloudCode",
            text_body=(
                f"Hello {user.full_name},\n\n"
                f"{payload.get('invited_by', 'An administrator')} invited you to join "
                f"{organization.name} on CloudCode.\n\n"
                f"Accept the invitation: {link}\n\n"
                f"This link works once and expires in {hours} hours.\n"
                "If you did not expect this email, you can ignore it."
            ),
        )
    )
    return True


def send_password_reset_email(
    session: Session,
    envelope: EventEnvelope,
    *,
    settings: Settings,
    secret_box: SecretBox,
    sender: EmailSender,
) -> bool:
    if not mark_event_processed(
        session, event_id=envelope.event_id, handler=SEND_PASSWORD_RESET_EMAIL
    ):
        return False
    user = UserRepository(session).get(UUID(envelope.payload["user_id"]))
    if user is None:
        return False
    token = secret_box.decrypt(envelope.payload["token_ciphertext"])
    link = f"{settings.frontend_base_url}/reset-password/#token={token}"
    minutes = settings.auth_password_reset_ttl_seconds // 60
    sender.send(
        EmailMessage(
            to=user.email,
            subject="Reset your CloudCode password",
            text_body=(
                f"Hello {user.full_name},\n\n"
                f"Someone asked to reset your CloudCode password. Reset it here: {link}\n\n"
                f"This link works once and expires in {minutes} minutes. Resetting signs out "
                "every device.\nIf this was not you, ignore this email: your password stays "
                "the same."
            ),
        )
    )
    return True
