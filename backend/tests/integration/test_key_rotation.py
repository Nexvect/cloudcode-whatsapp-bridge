"""Rotating ENCRYPTION_KEYS: every stored secret moves to the new key (Phase 10 drill)."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.tenancy import platform_scope
from app.infrastructure.crypto import DecryptionError, SecretBox
from app.infrastructure.outbox import OutboxEvent, add_event
from app.modules.operations import rotate_encryption_keys
from app.modules.whatsapp_accounts.models import MetaConnection
from tests.support import Factory

pytestmark = pytest.mark.integration


def _key() -> str:
    return Fernet.generate_key().decode()


def test_rotation_moves_every_secret_to_the_new_key(db_session: Session, factory: Factory) -> None:
    old_key, new_key = _key(), _key()
    old, both, new = SecretBox(old_key), SecretBox(f"{new_key},{old_key}"), SecretBox(new_key)

    user = factory.user()
    user.mfa_secret_encrypted = old.encrypt("mfa-seed")
    plain_user = factory.user()  # no MFA: nothing to do
    connections = []
    with platform_scope(db_session):
        for _ in range(2):  # two organizations: rotation is not limited to one tenant
            organization = factory.organization()
            connection = MetaConnection(
                organization_id=organization.id, token_ciphertext=old.encrypt("meta-token")
            )
            db_session.add(connection)
            connections.append(connection)
        event = add_event(
            db_session,
            event_type="test.email",
            aggregate_type="user",
            aggregate_id=user.id,
            payload={"user_id": str(user.id), "token_ciphertext": old.encrypt("link-token")},
        )
    db_session.flush()

    counts = rotate_encryption_keys(db_session, both)

    assert counts["mfa_secrets"] >= 1
    assert counts["whatsapp_secrets"] >= 2
    assert counts["outbox_payloads"] >= 1
    db_session.expire_all()
    assert new.decrypt(user.mfa_secret_encrypted or "") == "mfa-seed"
    assert plain_user.mfa_secret_encrypted is None
    with platform_scope(db_session):
        for connection in connections:
            assert new.decrypt(connection.token_ciphertext or "") == "meta-token"
        stored = db_session.scalars(select(OutboxEvent).where(OutboxEvent.id == event.id)).one()
        assert stored.payload["user_id"] == str(user.id)
        assert new.decrypt(str(stored.payload["token_ciphertext"])) == "link-token"


def test_the_old_key_alone_cannot_read_rotated_secrets(
    db_session: Session, factory: Factory
) -> None:
    old_key, new_key = _key(), _key()
    user = factory.user()
    user.mfa_secret_encrypted = SecretBox(old_key).encrypt("mfa-seed")
    db_session.flush()

    rotate_encryption_keys(db_session, SecretBox(f"{new_key},{old_key}"))

    with pytest.raises(DecryptionError):
        SecretBox(old_key).decrypt(user.mfa_secret_encrypted or "")
