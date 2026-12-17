"""Application settings.

All configuration comes from environment variables (or a local ``.env`` file in development).
Secrets are typed as ``SecretStr`` so they print as ``**********`` in logs, reprs and tracebacks.

Rule: nothing outside this module reads ``os.environ`` directly.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


# Environments where developer conveniences (API docs, auth bypass) may be enabled.
_DEVELOPER_ENVIRONMENTS = frozenset({Environment.LOCAL, Environment.TEST})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -------------------------------------------------------------------------
    app_name: str = "cloudcode-whatsapp-bridge"
    app_env: Environment = Environment.LOCAL
    app_version: str = "0.1.0"
    log_level: str = "INFO"
    log_json: bool = True

    # --- HTTP --------------------------------------------------------------------------------
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    trust_inbound_request_id: bool = True

    # --- Database ----------------------------------------------------------------------------
    database_url: SecretStr
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=5, ge=0, le=50)
    database_statement_timeout_ms: int = Field(default=30_000, ge=1_000)

    # --- Redis / Celery ----------------------------------------------------------------------
    redis_url: SecretStr

    # --- Outbox and idempotency --------------------------------------------------------------
    outbox_relay_interval_seconds: float = Field(default=2.0, gt=0)
    outbox_relay_batch_size: int = Field(default=100, ge=1, le=1_000)
    outbox_max_attempts: int = Field(default=10, ge=1)
    idempotency_key_ttl_hours: int = Field(default=24, ge=1)

    # --- Meta (used from Work Package 3; declared now so config is complete) -----------------
    meta_graph_api_version: str = "v27.0"
    meta_embedded_signup_version: str = "v5"
    meta_app_id: str | None = None
    meta_app_secret: SecretStr | None = None
    meta_webhook_verify_token: SecretStr | None = None

    # --- Temporary development auth (removed when Work Package 2 adds real auth) -------------
    auth_dev_bypass: bool = False

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Accept a comma-separated string, e.g. ``http://localhost:3000,https://app.example.com``."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _refuse_unsafe_production_settings(self) -> Self:
        if not self.is_developer_environment:
            if self.auth_dev_bypass:
                msg = "AUTH_DEV_BYPASS may only be enabled in local or test environments"
                raise ValueError(msg)
            if "*" in self.cors_allowed_origins:
                msg = "Wildcard CORS origins are not allowed outside local/test environments"
                raise ValueError(msg)
        return self

    @property
    def is_developer_environment(self) -> bool:
        return self.app_env in _DEVELOPER_ENVIRONMENTS


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (read once, then cached)."""
    return Settings()  # required values (DATABASE_URL, REDIS_URL) come from the environment
