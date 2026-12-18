"""Re-encrypt every stored secret with the newest key (`app.cli rotate-encryption-keys`)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.tenancy import platform_scope
from app.infrastructure.crypto import SecretBox
from app.infrastructure.outbox import rotate_payload_secrets
from app.modules.identity import rotate_secrets as rotate_identity_secrets
from app.modules.whatsapp_accounts import rotate_secrets as rotate_whatsapp_secrets


def rotate_encryption_keys(session: Session, box: SecretBox) -> dict[str, int]:
    """Counts of values re-encrypted, by place. The caller commits."""
    with platform_scope(session):
        return {
            "mfa_secrets": rotate_identity_secrets(session, box),
            "whatsapp_secrets": rotate_whatsapp_secrets(session, box),
            "outbox_payloads": rotate_payload_secrets(session, box),
        }
