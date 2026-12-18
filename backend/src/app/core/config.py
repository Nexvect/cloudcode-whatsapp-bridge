"""Application settings.

All configuration comes from environment variables (or a local ``.env`` file in development).
Secrets are typed as ``SecretStr`` so they print as ``**********`` in logs, reprs and tracebacks.

Rule: nothing outside this module reads ``os.environ`` directly.
"""

from __future__ import annotations

import os
from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


# Environments where developer conveniences (API docs, console email) may be enabled.
_DEVELOPER_ENVIRONMENTS = frozenset({Environment.LOCAL, Environment.TEST})


class EmailProvider(StrEnum):
    CONSOLE = "console"  # development: write emails to the log instead of sending them
    SMTP = "smtp"  # Mailpit locally; Amazon SES / any provider's SMTP endpoint in production


_MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # APP_ENV_FILE="" disables the file (the test suite does this, so a developer's
        # personal .env can never change test results).
        env_file=os.environ.get("APP_ENV_FILE", ".env") or None,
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

    # --- Meta (spec sections 6.5 and 7) -------------------------------------------------------
    # "graph" = the real Graph API. "fake" = an in-process pretend Meta (local/test only), so the
    # whole onboarding flow can be developed and demonstrated before the Meta app is approved.
    meta_client_mode: Literal["graph", "fake"] = "graph"
    meta_graph_base_url: str = "https://graph.facebook.com"
    meta_graph_api_version: str = "v27.0"
    meta_embedded_signup_version: Literal["v5"] = "v5"  # set explicitly (spec section 7.1)
    meta_app_id: str | None = None
    meta_app_secret: SecretStr | None = None
    meta_embedded_signup_config_id: str | None = None
    meta_webhook_verify_token: SecretStr | None = None
    meta_http_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    meta_onboarding_session_ttl_seconds: int = Field(default=1_800, ge=300, le=24 * 3_600)
    meta_template_sync_interval_seconds: int = Field(default=6 * 3_600, ge=300)
    meta_token_check_interval_seconds: int = Field(default=24 * 3_600, ge=3_600)
    meta_webhook_max_body_bytes: int = Field(default=1_000_000, ge=10_000)

    # --- Messaging (spec section 10) ---
    # Safety cap per sender number when Meta gives no lower limit. Not Meta's real capacity:
    # tune it per deployment (spec 10.7 forbids copying a fixed number as universal truth).
    messaging_default_messages_per_second: int = Field(default=10, ge=1, le=1_000)
    messaging_max_send_attempts: int = Field(default=5, ge=1, le=20)
    # A send stuck in SENDING this long (worker crashed mid-call) becomes UNKNOWN_OUTCOME.
    messaging_sending_stuck_after_seconds: int = Field(default=300, ge=30)
    messaging_sweep_interval_seconds: float = Field(default=15.0, gt=0)
    messaging_paused_recheck_seconds: int = Field(default=60, ge=5)
    messaging_text_max_length: int = Field(default=4_096, ge=1, le=4_096)

    # --- Inbox real-time updates (Phase 6) ----------------------------------------------------
    # A browser's EventSource cannot send an Authorization header, so it opens the stream with
    # a short-lived, single-use ticket issued to a signed-in caller.
    inbox_stream_ticket_ttl_seconds: int = Field(default=30, ge=5, le=300)
    # Streams end after this long; the browser reconnects with a new ticket, so a revoked
    # sign-in or membership cannot keep a stream open forever.
    inbox_stream_max_seconds: float = Field(default=900.0, gt=0, le=3_600)
    inbox_stream_heartbeat_seconds: float = Field(default=20.0, gt=0)
    inbox_stream_recheck_seconds: float = Field(default=30.0, gt=0)

    # --- Media storage (Phase 4b) -------------------------------------------------------------
    # "s3" = any S3-compatible store (MinIO locally, AWS S3 or similar in production).
    # "memory" = an in-process dict (local/test only): files vanish when the process stops.
    storage_backend: Literal["s3", "memory"] = "s3"
    storage_bucket: str = "cloudcode-media"
    storage_region: str = "us-east-1"
    # Where the API and workers reach the store (e.g. http://minio:9000). None = AWS S3.
    storage_endpoint_url: str | None = None
    # Where BROWSERS reach the store, used only to sign download links (e.g.
    # http://localhost:9000). None = the same as ``storage_endpoint_url``.
    storage_public_endpoint_url: str | None = None
    storage_access_key_id: SecretStr | None = None
    storage_secret_access_key: SecretStr | None = None
    # A signed download link works for this long, and only after a permission check.
    media_download_url_ttl_seconds: int = Field(default=300, ge=30, le=3_600)
    # Size limits per kind. The defaults are Meta's own WhatsApp limits; lower them freely.
    media_max_image_bytes: int = Field(default=5 * 1024 * 1024, ge=1)
    media_max_audio_bytes: int = Field(default=16 * 1024 * 1024, ge=1)
    media_max_video_bytes: int = Field(default=16 * 1024 * 1024, ge=1)
    media_max_document_bytes: int = Field(default=100 * 1024 * 1024, ge=1)
    media_max_sticker_bytes: int = Field(default=500 * 1024, ge=1)
    # Meta's media URLs must point at one of these hosts before we send our token there.
    meta_media_download_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["lookaside.fbsbx.com"]
    )
    # Download attempts per inbound file before it is marked FAILED.
    media_download_max_attempts: int = Field(default=5, ge=1, le=20)
    # A download or upload untouched this long was left by a lost worker: the sweeper acts.
    media_stale_after_seconds: int = Field(default=900, ge=60)
    # An agent's upload that no message used within this time is deleted.
    media_unattached_ttl_seconds: int = Field(default=86_400, ge=3600)

    # --- Contacts and CSV (Phase 5) -----------------------------------------------------------
    contacts_import_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1_024)
    contacts_import_max_rows: int = Field(default=50_000, ge=1)
    # Rows per database transaction in an import: a crash loses at most one chunk of work,
    # and a re-run continues after the last committed chunk.
    contacts_import_chunk_rows: int = Field(default=500, ge=1, le=10_000)
    # Rows shown by the preview before an import is started.
    contacts_import_preview_rows: int = Field(default=20, ge=1, le=100)
    # An export file is deleted this long after it is ready.
    contacts_export_retention_seconds: int = Field(default=24 * 3_600, ge=600)
    # A queued or running import/export untouched this long was left by a lost worker.
    contacts_job_stale_after_seconds: int = Field(default=600, ge=60)

    # --- Automation (Phase 7) ------------------------------------------------------------------
    # All rules together act on one conversation at most this many times an hour (loop guard).
    automation_max_runs_per_conversation_hour: int = Field(default=10, ge=1, le=1_000)
    # How often the "no reply" check runs.
    automation_no_reply_interval_seconds: float = Field(default=60.0, ge=10)

    # --- Bulk messaging (Phase 8) ---------------------------------------------------------------
    # Recipients handed to the messaging service per batch. Pause and cancel are checked between
    # batches, so smaller batches stop sooner.
    bulk_batch_size: int = Field(default=100, ge=1, le=1_000)
    # At most this many of a run's messages may wait in the outbound queue at once. A paused run
    # still sends what is already queued, so this also bounds what goes out after a pause.
    bulk_max_in_flight: int = Field(default=200, ge=1, le=10_000)
    # How often the scheduler starts due runs and moves running ones forward.
    bulk_tick_interval_seconds: float = Field(default=5.0, ge=1)
    bulk_max_recipients_per_run: int = Field(default=50_000, ge=1, le=1_000_000)

    # --- Reports, notifications and platform operations (Phase 9) -----------------------------
    # Longest date range one report request may cover, so a report stays one cheap query.
    reports_max_range_days: int = Field(default=92, ge=1, le=366)
    # Support access to a customer's data is time-bound: default and longest window.
    support_access_default_minutes: int = Field(default=60, ge=5, le=480)
    support_access_max_minutes: int = Field(default=240, ge=5, le=1_440)
    # Most rows one audit CSV export may hold (narrow the filters for more).
    audit_export_max_rows: int = Field(default=10_000, ge=1, le=100_000)
    # ``GET /metrics`` (Prometheus) answers only with this bearer token. None = endpoint off.
    metrics_token: SecretStr | None = None
    # Error monitoring (Sentry-compatible DSN). Used only if ``sentry_sdk`` is installed.
    error_monitoring_dsn: SecretStr | None = None

    # --- Public URLs ---------------------------------------------------------------------------
    # Used to build links in emails (password reset, invitations).
    frontend_base_url: str = "http://localhost:3000"

    # --- Authentication (spec section 19.4) --------------------------------------------------
    # Signs short-lived access tokens (JWT, HS256). At least 32 random bytes outside local/test.
    auth_access_token_secret: SecretStr
    # Server-side secret mixed into every stored token hash (refresh, reset, invitation, recovery
    # codes). A database leak alone is then not enough to check guessed tokens.
    auth_refresh_token_pepper: SecretStr
    auth_access_token_ttl_seconds: int = Field(default=900, ge=60, le=3_600)
    auth_refresh_token_ttl_seconds: int = Field(default=30 * 24 * 3_600, ge=3_600)
    auth_password_reset_ttl_seconds: int = Field(default=30 * 60, ge=300, le=24 * 3_600)
    auth_invitation_ttl_seconds: int = Field(default=7 * 24 * 3_600, ge=3_600)
    auth_mfa_challenge_ttl_seconds: int = Field(default=300, ge=60, le=900)
    # Browsers treat http://localhost as secure, but some (Safari) do not: local may disable it.
    auth_cookie_secure: bool = True
    # Rate limits: attempts per window (seconds).
    auth_login_attempts_per_email: int = Field(default=10, ge=1)
    auth_login_attempts_per_ip: int = Field(default=50, ge=1)
    auth_rate_limit_window_seconds: int = Field(default=900, ge=60)

    # --- Encryption at rest (MFA secrets now; Meta tokens in Work Package 3) ------------------
    # Comma-separated Fernet keys, newest first. Old keys stay listed (decrypt only) during a
    # rotation. Generate one with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_keys: SecretStr

    # --- Email ---------------------------------------------------------------------------------
    email_provider: EmailProvider = EmailProvider.CONSOLE
    email_from_address: str = "CloudCode <no-reply@localhost>"
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65_535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_use_tls: bool = False

    @field_validator("cors_allowed_origins", "meta_media_download_hosts", mode="before")
    @classmethod
    def _split_comma_separated(cls, value: object) -> object:
        """Accept a comma-separated string, e.g. ``http://localhost:3000,https://app.example.com``."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _refuse_unsafe_production_settings(self) -> Self:
        if not self.is_developer_environment:
            for name in ("auth_access_token_secret", "auth_refresh_token_pepper"):
                secret: SecretStr = getattr(self, name)
                if len(secret.get_secret_value()) < _MIN_SECRET_LENGTH or "dev-only" in (
                    secret.get_secret_value()
                ):
                    msg = f"{name.upper()} must be a random value of at least 32 characters"
                    raise ValueError(msg)
            if not self.auth_cookie_secure:
                msg = "AUTH_COOKIE_SECURE may only be disabled in local or test environments"
                raise ValueError(msg)
            if self.email_provider is EmailProvider.CONSOLE:
                msg = "EMAIL_PROVIDER=console is only for local or test environments"
                raise ValueError(msg)
            if self.meta_client_mode == "fake":
                msg = "META_CLIENT_MODE=fake is only for local or test environments"
                raise ValueError(msg)
            if self.storage_backend == "memory":
                msg = "STORAGE_BACKEND=memory is only for local or test environments"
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
    return Settings()  # required values (DATABASE_URL, secrets, ...) come from the environment
