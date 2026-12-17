"""Email tasks: the link contains a working token, and a redelivered event sends nothing twice."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.email import EmailMessage
from app.infrastructure.outbox import EventEnvelope, OutboxEvent
from app.modules.identity.emails import send_invitation_email, send_password_reset_email
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration


class FakeSender:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)


def latest_envelope(session: Session) -> EventEnvelope:
    event = session.scalars(select(OutboxEvent).order_by(OutboxEvent.id.desc())).first()
    assert event is not None
    return EventEnvelope.from_event(event)


def test_password_reset_email_link_works_and_is_sent_once(
    client: TestClient, factory: Factory, db_session: Session
) -> None:
    factory.user("ali@example.test")
    client.post("/api/v1/auth/forgot-password", json={"email": "ali@example.test"})
    envelope, sender = latest_envelope(db_session), FakeSender()

    def deliver() -> bool:
        return send_password_reset_email(
            db_session,
            envelope,
            settings=get_settings(),
            secret_box=get_secret_box(),
            sender=sender,
        )

    assert deliver() is True
    assert deliver() is False  # the same event delivered again (at-least-once broker)

    assert len(sender.sent) == 1
    message = sender.sent[0]
    assert message.to == "ali@example.test"
    # The token travels in the URL fragment (#), which browsers never send to a server.
    assert "/reset-password/#token=" in message.text_body
    token = message.text_body.split("#token=")[1].split()[0]
    reset = client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": "fresh passphrase 99"}
    )
    assert reset.status_code == 204


def test_invitation_email_names_the_organization(
    client: TestClient, factory: Factory, db_session: Session
) -> None:
    organization, admin = factory.org_with_admin()
    client.post(
        org_url(organization.id, "/users"),
        json={"email": "new@example.test", "full_name": "New", "role": "agent"},
        headers=admin,
    )
    sender = FakeSender()
    send_invitation_email(
        db_session,
        latest_envelope(db_session),
        settings=get_settings(),
        secret_box=get_secret_box(),
        sender=sender,
    )
    assert sender.sent[0].subject == f"You are invited to {organization.name} on CloudCode"
    assert "/accept-invitation/#token=" in sender.sent[0].text_body
