"""Stored secrets of this module, for key rotation: Meta tokens, signup codes, number PINs."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.infrastructure.crypto import SecretBox
from app.infrastructure.key_rotation import rotate_columns
from app.modules.whatsapp_accounts.models import (
    MetaConnection,
    MetaOnboardingSession,
    MetaPhoneNumber,
)


def rotate_secrets(session: Session, box: SecretBox) -> int:
    return (
        rotate_columns(session, box, MetaConnection.token_ciphertext)
        + rotate_columns(session, box, MetaOnboardingSession.code_ciphertext)
        + rotate_columns(session, box, MetaPhoneNumber.registration_pin_ciphertext)
    )
