"""Typed views of the Graph API responses we use (API payloads, not database tables).

``extra="ignore"``: Meta adds fields all the time, and a new field must never break us.
Meta IDs are kept as STRINGS: they are large numbers, and JavaScript (our frontend) cannot
represent integers above 2^53 exactly. A WABA ID like 104996122399160 is fine as a number
today, but nothing guarantees tomorrow's IDs will be.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _MetaModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    @field_validator("id", mode="before", check_fields=False)
    @classmethod
    def _id_as_string(cls, value: object) -> object:
        return str(value) if isinstance(value, int) else value


class TokenGrant(BaseModel):
    """Result of exchanging an Embedded Signup code. ``repr=False`` keeps it out of logs."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    access_token: str = Field(repr=False)
    token_type: str | None = None
    expires_in: int | None = None


class TokenInfo(BaseModel):
    """``debug_token``: is the token valid, and which assets may it touch?"""

    model_config = ConfigDict(extra="ignore", frozen=True)

    is_valid: bool = False
    app_id: str | None = None
    type: str | None = None
    expires_at: int | None = None  # 0 = never expires
    scopes: list[str] = Field(default_factory=list)
    granular_scopes: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("app_id", mode="before")
    @classmethod
    def _app_id_as_string(cls, value: object) -> object:
        return str(value) if isinstance(value, int) else value

    @property
    def expires_at_datetime(self) -> datetime | None:
        if not self.expires_at:
            return None
        return datetime.fromtimestamp(self.expires_at, tz=UTC)

    def target_ids(self, scope: str) -> list[str]:
        """Asset IDs this token was granted ``scope`` for. Empty = not granted per asset."""
        for grant in self.granular_scopes:
            if grant.get("scope") == scope:
                return [str(target) for target in grant.get("target_ids") or []]
        return []


class BusinessInfo(_MetaModel):
    id: str
    name: str | None = None


class MessagingAccountInfo(_MetaModel):
    """A WhatsApp Business Account (WABA), called "Messaging Account" in Meta's newer docs."""

    id: str
    name: str | None = None
    currency: str | None = None
    timezone_id: str | None = None
    message_template_namespace: str | None = None
    owner_business_info: BusinessInfo | None = None


class PhoneNumberInfo(_MetaModel):
    id: str
    display_phone_number: str
    verified_name: str | None = None
    status: str | None = None
    quality_rating: str | None = None
    platform_type: str | None = None  # "CLOUD_API" once registered; "NOT_APPLICABLE" before
    code_verification_status: str | None = None
    name_status: str | None = None
    messaging_limit_tier: str | None = None
    is_on_biz_app: bool | None = None  # Coexistence indicator, when Meta returns it
    throughput: dict[str, Any] | None = None

    @property
    def is_registered(self) -> bool:
        return self.platform_type == "CLOUD_API"


class TemplateInfo(_MetaModel):
    id: str
    name: str
    language: str
    category: str | None = None
    status: str | None = None
    quality_score: dict[str, Any] | None = None
    components: list[dict[str, Any]] = Field(default_factory=list)
    parameter_format: str | None = None


class MediaInfo(_MetaModel):
    """``GET /{media-id}``: where to download a received file, and what Meta says it is.

    ``url`` works for about five minutes and needs the same token in an Authorization header.
    """

    id: str
    url: str = Field(repr=False)
    mime_type: str | None = None
    sha256: str | None = None
    file_size: int | None = None
