"""The public Meta webhook endpoint's logic (spec section 9).

Order matters: read the raw bytes, check the size, check the signature, and only then parse
JSON. Nothing about the tenant is decided here: rows are stored as they came and the worker
resolves the tenant from our own registry.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.infrastructure import outbox
from app.infrastructure.meta.fake import FakeMeta
from app.modules.webhooks.events import WEBHOOK_RECEIVED
from app.modules.webhooks.models import WebhookEvent

logger = get_logger(__name__)

SIGNATURE_HEADER = "X-Hub-Signature-256"
_SIGNATURE_PREFIX = "sha256="


class WebhookRejectedError(Exception):
    """The request is not a valid Meta webhook. ``status_code`` is what Meta gets back."""

    def __init__(self, status_code: int, reason: str) -> None:
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason


def verify_subscription(
    settings: Settings, *, mode: str | None, token: str | None, challenge: str | None
) -> str:
    """Meta's one-time handshake when the callback URL is saved. Returns the challenge."""
    expected = settings.meta_webhook_verify_token
    if (
        mode != "subscribe"
        or expected is None
        or token is None
        or challenge is None
        or not hmac.compare_digest(token.encode(), expected.get_secret_value().encode())
    ):
        raise WebhookRejectedError(403, "verification_failed")
    return challenge


def app_secret(settings: Settings) -> str | None:
    if settings.meta_app_secret is not None:
        return settings.meta_app_secret.get_secret_value()
    if settings.meta_client_mode == "fake":
        return FakeMeta.APP_SECRET
    return None


def sign(body: bytes, secret: str) -> str:
    """The ``X-Hub-Signature-256`` value Meta would send for ``body``."""
    return _SIGNATURE_PREFIX + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def check_signature(settings: Settings, body: bytes, header: str | None) -> None:
    secret = app_secret(settings)
    if secret is None:
        # Cannot check anything without the App Secret: refuse rather than trust the payload.
        logger.error("webhooks.app_secret_missing")
        raise WebhookRejectedError(503, "not_configured")
    if not header or not hmac.compare_digest(header.encode(), sign(body, secret).encode()):
        logger.warning(
            "security.webhook_signature_invalid",
            signature_present=bool(header),
            body_bytes=len(body),
        )
        raise WebhookRejectedError(401, "invalid_signature")


def dedup_key(entry_id: str, field: str, value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(f"{entry_id}\x1f{field}\x1f{canonical}".encode()).hexdigest()


def _changes(document: Any) -> list[dict[str, Any]]:
    """One row per ``entry[].changes[]`` item, as plain dicts ready to insert."""
    rows: list[dict[str, Any]] = []
    if not isinstance(document, dict):
        return rows
    for entry in document.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        entry_id = str(entry.get("id") or "")
        for change in entry.get("changes") or []:
            if not isinstance(change, dict) or not isinstance(change.get("field"), str):
                continue
            field = change["field"][:64]
            value = change.get("value")
            metadata = value.get("metadata") if isinstance(value, dict) else None
            phone_id = metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            rows.append(
                {
                    "field": field,
                    "meta_waba_id": entry_id[:64] or None,
                    "meta_phone_number_id": str(phone_id)[:64] if phone_id else None,
                    "payload": {
                        "object": document.get("object"),
                        "entry_id": entry_id,
                        "field": field,
                        "value": value,
                    },
                    "dedup_key": dedup_key(entry_id, field, value),
                }
            )
    return rows


def receive(session: Session, settings: Settings, body: bytes, signature: str | None) -> int:
    """Store a signed webhook delivery. Returns how many NEW change rows were stored."""
    if len(body) > settings.meta_webhook_max_body_bytes:
        raise WebhookRejectedError(413, "too_large")
    check_signature(settings, body, signature)
    try:
        document = json.loads(body)
    except ValueError as exc:
        raise WebhookRejectedError(400, "invalid_json") from exc

    stored = 0
    for row in _changes(document):
        new_id: UUID | None = session.execute(
            insert(WebhookEvent)
            .values(**row)
            .on_conflict_do_nothing(index_elements=["dedup_key"])
            .returning(WebhookEvent.id)
        ).scalar_one_or_none()
        if new_id is None:
            continue  # Meta re-delivered a change we already have
        stored += 1
        outbox.add_event(
            session,
            event_type=WEBHOOK_RECEIVED,
            aggregate_type="webhook_event",
            aggregate_id=new_id,
            payload={"webhook_event_id": str(new_id)},
        )
    session.commit()
    return stored
