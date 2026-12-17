"""Unit tests for the core layer (no database, no network)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Environment, Settings
from app.core.context import generate_request_id, is_valid_request_id
from app.core.ids import new_id
from app.core.logging import REDACTED, redact_sensitive_values
from app.core.time import utcnow

STRONG = "x" * 48
REQUIRED: dict[str, object] = {
    "database_url": "postgresql+psycopg://u:p@h/db",
    "redis_url": "redis://h:6379/0",
    "auth_access_token_secret": STRONG,
    "auth_refresh_token_pepper": STRONG,
    "encryption_keys": "unused-in-these-tests",
    "email_provider": "smtp",
    "storage_backend": "s3",  # the test run's environment says "memory"
}


def make_settings(**overrides: Any) -> Settings:
    return Settings.model_validate({**REQUIRED, **overrides})


class TestIds:
    def test_is_uuid_version_7_with_rfc_variant(self) -> None:
        value = new_id()
        assert value.version == 7
        assert value.variant == "specified in RFC 4122"

    def test_ids_are_unique_and_strictly_increasing(self) -> None:
        ids = [new_id() for _ in range(10_000)]
        assert len(set(ids)) == len(ids)
        assert ids == sorted(ids)

    def test_embeds_current_unix_time_in_milliseconds(self) -> None:
        timestamp_ms = new_id().int >> 80
        now_ms = int(datetime.now(UTC).timestamp() * 1000)
        assert abs(now_ms - timestamp_ms) < 5_000


class TestSettings:
    def test_comma_separated_origins_are_split(self) -> None:
        settings = make_settings(cors_allowed_origins="http://a.test, http://b.test")
        assert settings.cors_allowed_origins == ["http://a.test", "http://b.test"]

    def test_production_settings_with_strong_secrets_are_accepted(self) -> None:
        assert make_settings(app_env=Environment.PRODUCTION).app_env is Environment.PRODUCTION

    @pytest.mark.parametrize("env", [Environment.STAGING, Environment.PRODUCTION])
    @pytest.mark.parametrize("secret", ["too-short", "dev-only-but-long-enough-0123456789abcdef"])
    def test_weak_or_dev_secrets_are_refused_outside_local(
        self, env: Environment, secret: str
    ) -> None:
        with pytest.raises(ValidationError, match="AUTH_ACCESS_TOKEN_SECRET"):
            make_settings(app_env=env, auth_access_token_secret=secret)

    def test_insecure_cookies_are_refused_in_production(self) -> None:
        with pytest.raises(ValidationError, match="AUTH_COOKIE_SECURE"):
            make_settings(app_env=Environment.PRODUCTION, auth_cookie_secure=False)

    def test_console_email_is_refused_in_production(self) -> None:
        with pytest.raises(ValidationError, match="EMAIL_PROVIDER"):
            make_settings(app_env=Environment.PRODUCTION, email_provider="console")

    def test_wildcard_cors_is_refused_in_production(self) -> None:
        with pytest.raises(ValidationError, match="Wildcard CORS"):
            make_settings(app_env=Environment.PRODUCTION, cors_allowed_origins="*")

    def test_secrets_are_hidden_when_printed(self) -> None:
        settings = make_settings(meta_app_secret="super-secret-value")
        assert "super-secret-value" not in repr(settings)
        assert "u:p@h" not in str(settings.model_dump())


class TestRequestIds:
    def test_generated_ids_are_valid(self) -> None:
        assert is_valid_request_id(generate_request_id())

    @pytest.mark.parametrize(
        "value", ["", "short", "has space here", "evil\nlog-line", "<script>alert(1)</script>"]
    )
    def test_unsafe_inbound_values_are_rejected(self, value: str) -> None:
        assert not is_valid_request_id(value)


class TestLogRedaction:
    def test_sensitive_keys_are_redacted_recursively(self) -> None:
        event = {
            "event": "meta.request",
            "access_token": "EAAG-secret",
            "headers": {"Authorization": "Bearer xyz", "Accept": "application/json"},
            "items": [{"password": "hunter2", "name": "ok"}],
        }
        result = redact_sensitive_values(None, "info", event)
        assert result["access_token"] == REDACTED
        assert result["headers"] == {"Authorization": REDACTED, "Accept": "application/json"}
        assert result["items"] == [{"password": REDACTED, "name": "ok"}]
        assert result["event"] == "meta.request"


def test_utcnow_is_timezone_aware() -> None:
    assert utcnow().tzinfo is UTC
