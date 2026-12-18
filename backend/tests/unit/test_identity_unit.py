"""Unit tests for the identity building blocks: passwords, tokens, crypto, permissions."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import jwt
import pytest
from cryptography.fernet import Fernet

from app.core.config import get_settings
from app.core.errors import AuthenticationRequiredError
from app.core.time import utcnow
from app.infrastructure.crypto import DecryptionError, SecretBox, hash_token
from app.modules.identity.models import OrganizationRole, PlatformRole
from app.modules.identity.passwords import (
    WeakPasswordError,
    hash_password,
    validate_new_password,
    verify_password,
)
from app.modules.identity.permissions import (
    Permission,
    PlatformPermission,
    permissions_for,
    platform_permissions_for,
)
from app.modules.identity.tokens import (
    decode_access_token,
    decode_mfa_challenge,
    issue_access_token,
    issue_mfa_challenge,
)


class TestPasswords:
    def test_hash_is_salted_and_verifies(self) -> None:
        first, second = hash_password("a long passphrase"), hash_password("a long passphrase")
        assert first != second  # random salt: equal passwords, different hashes
        assert first.startswith("$argon2id$")
        assert verify_password(first, "a long passphrase")
        assert not verify_password(first, "a long passphrasE")

    def test_unknown_user_never_verifies(self) -> None:
        assert not verify_password(None, "timing-equaliser-not-a-real-password")

    @pytest.mark.parametrize(
        ("password", "fragment"),
        [("short", "at least"), ("x" * 129, "at most"), ("Ali@Example.test", "email")],
    )
    def test_policy(self, password: str, fragment: str) -> None:
        with pytest.raises(WeakPasswordError, match=fragment):
            validate_new_password(password, email="ali@example.test")


class TestTokens:
    def test_access_token_round_trip(self) -> None:
        settings = get_settings()
        user_id, family = uuid4(), uuid4()
        claims = decode_access_token(
            settings, issue_access_token(settings, user_id=user_id, session_family_id=family)
        )
        assert (claims.user_id, claims.session_family_id) == (user_id, family)

    def test_mfa_challenge_is_not_an_access_token(self) -> None:
        settings = get_settings()
        challenge = issue_mfa_challenge(settings, user_id=uuid4())
        with pytest.raises(AuthenticationRequiredError):
            decode_access_token(settings, challenge)  # wrong audience

    def test_access_token_is_not_an_mfa_challenge(self) -> None:
        settings = get_settings()
        token = issue_access_token(settings, user_id=uuid4(), session_family_id=uuid4())
        with pytest.raises(AuthenticationRequiredError):
            decode_mfa_challenge(settings, token)

    def test_unsigned_alg_none_token_is_rejected(self) -> None:
        settings = get_settings()
        forged = jwt.encode(
            {
                "sub": str(uuid4()),
                "sid": str(uuid4()),
                "aud": "cloudcode-api",
                "iss": settings.app_name,
                "iat": utcnow(),
                "exp": utcnow() + timedelta(hours=1),
            },
            key="",  # "none" algorithm: no signature at all
            algorithm="none",
        )
        with pytest.raises(AuthenticationRequiredError):
            decode_access_token(settings, forged)

    def test_token_signed_with_another_key_is_rejected(self) -> None:
        settings = get_settings()
        forged = jwt.encode(
            {
                "sub": str(uuid4()),
                "sid": str(uuid4()),
                "aud": "cloudcode-api",
                "iss": settings.app_name,
                "iat": utcnow(),
                "exp": utcnow() + timedelta(hours=1),
            },
            "attacker-key-attacker-key-attacker-key",
            algorithm="HS256",
        )
        with pytest.raises(AuthenticationRequiredError):
            decode_access_token(settings, forged)

    def test_expired_token_is_rejected(self) -> None:
        settings = get_settings()
        expired = jwt.encode(
            {
                "sub": str(uuid4()),
                "sid": str(uuid4()),
                "aud": "cloudcode-api",
                "iss": settings.app_name,
                "iat": utcnow() - timedelta(hours=2),
                "exp": utcnow() - timedelta(hours=1),
            },
            settings.auth_access_token_secret.get_secret_value(),
            algorithm="HS256",
        )
        with pytest.raises(AuthenticationRequiredError):
            decode_access_token(settings, expired)


class TestCrypto:
    def test_token_hash_depends_on_pepper(self) -> None:
        assert hash_token("abc", "pepper-1") == hash_token("abc", "pepper-1")
        assert hash_token("abc", "pepper-1") != hash_token("abc", "pepper-2")

    def test_secret_box_rotation(self) -> None:
        old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        ciphertext = SecretBox(old_key).encrypt("meta-token")
        # During rotation the new key is listed first and the old key is kept for decryption.
        rotating = SecretBox(f"{new_key},{old_key}")
        assert rotating.decrypt(ciphertext) == "meta-token"
        rotated = rotating.rotate(ciphertext)
        assert SecretBox(new_key).decrypt(rotated) == "meta-token"
        with pytest.raises(DecryptionError):
            SecretBox(new_key).decrypt(ciphertext)  # old ciphertext needs the old key


class TestPermissions:
    def test_admin_has_every_permission(self) -> None:
        assert permissions_for(OrganizationRole.ADMIN) == frozenset(Permission)

    def test_managers_and_agents_cannot_manage_users_or_settings(self) -> None:
        for role in (OrganizationRole.MANAGER, OrganizationRole.AGENT):
            granted = permissions_for(role)
            assert Permission.USERS_MANAGE not in granted
            assert Permission.ORGANIZATION_UPDATE not in granted
            assert Permission.TEAMS_MANAGE not in granted

    def test_agents_cannot_run_bulk_or_manage_automation(self) -> None:
        granted = permissions_for(OrganizationRole.AGENT)
        assert Permission.BULK_MANAGE not in granted
        assert Permission.AUTOMATION_MANAGE not in granted
        assert Permission.INBOX_HANDLE in granted

    def test_platform_support_is_read_only(self) -> None:
        granted = platform_permissions_for(frozenset({PlatformRole.ADMIN_SUPPORT}))
        # Phase 9: support can look (health, audit, time-boxed read-only access), never change.
        assert granted == frozenset(
            {
                PlatformPermission.ORGANIZATIONS_READ,
                PlatformPermission.OPERATIONS_READ,
                PlatformPermission.AUDIT_READ,
                PlatformPermission.SUPPORT_ACCESS,
            }
        )
        assert PlatformPermission.OPERATIONS_MANAGE not in granted
        assert PlatformPermission.OUTBOUND_PAUSE not in granted
