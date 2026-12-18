"""Stored secrets of this module, for key rotation: the MFA seeds."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.infrastructure.crypto import SecretBox
from app.infrastructure.key_rotation import rotate_columns
from app.modules.identity.models import User


def rotate_secrets(session: Session, box: SecretBox) -> int:
    return rotate_columns(
        session, box, User.mfa_secret_encrypted, User.mfa_pending_secret_encrypted
    )
