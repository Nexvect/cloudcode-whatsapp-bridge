"""Outgoing email behind one small interface, so business code never knows the provider.

* ``console``: development and tests. Writes the email to the log instead of sending it.
* ``smtp``: Mailpit locally (a fake inbox at http://localhost:8025), Amazon SES or any other
  provider's SMTP endpoint in production.

Emails are always sent from background tasks (via the outbox), never inside an HTTP request:
a slow mail server must not slow down or break a login page.
"""

from __future__ import annotations

import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage as MimeMessage
from functools import lru_cache
from typing import Protocol

from app.core.config import EmailProvider, Settings, get_settings
from app.core.errors import TransientError
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class EmailMessage:
    to: str
    subject: str
    text_body: str


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


class ConsoleEmailSender:
    def send(self, message: EmailMessage) -> None:
        # Development only (settings refuse this provider elsewhere), so logging the body,
        # which contains one-time links, is acceptable here and makes local testing easy.
        logger.info("email.console", to=message.to, subject=message.subject, body=message.text_body)


class SmtpEmailSender:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def send(self, message: EmailMessage) -> None:
        settings = self._settings
        mime = MimeMessage()
        mime["From"] = settings.email_from_address
        mime["To"] = message.to
        mime["Subject"] = message.subject
        mime.set_content(message.text_body)
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
                if settings.smtp_use_tls:
                    smtp.starttls(context=ssl.create_default_context())
                if settings.smtp_username and settings.smtp_password:
                    smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
                smtp.send_message(mime)
        except (OSError, smtplib.SMTPException) as exc:
            # Network/server problems are temporary: the task retries with backoff.
            raise TransientError("Email delivery failed.") from exc
        logger.info("email.sent", subject=message.subject)


@lru_cache
def get_email_sender() -> EmailSender:
    settings = get_settings()
    if settings.email_provider is EmailProvider.SMTP:
        return SmtpEmailSender(settings)
    return ConsoleEmailSender()
