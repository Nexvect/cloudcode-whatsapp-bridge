from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.modules.whatsapp_accounts.models import (
    AssetStatus,
    ConnectionMode,
    ConnectionState,
    SyncState,
)


def _id_to_str(value: object) -> object:
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


# Meta IDs: digits only. Rejecting anything else stops odd input (paths, URLs) early.
MetaId = Annotated[str, BeforeValidator(_id_to_str), StringConstraints(pattern=r"^\d{1,32}$")]


# --- Embedded Signup -------------------------------------------------------------------------


class EmbeddedSignupSessionInfo(BaseModel):
    """The ``data`` of the WA_EMBEDDED_SIGNUP message the Meta popup posts to our page.

    v5 (spec section 7.3): ``messaging_account_ids`` is the current field; ``waba_id`` is the
    older one, still accepted and folded into the list. ``extra="ignore"``: Meta may add
    fields, and an unknown field must not break onboarding.

    These IDs come from the BROWSER, so they are hints only. The backend uses only the assets
    the token is actually granted (``debug_token``), never these values as proof of access.
    """

    model_config = ConfigDict(extra="ignore")

    business_id: MetaId | None = None
    phone_number_id: MetaId | None = None
    messaging_account_ids: list[MetaId] = Field(default_factory=list, max_length=50)
    waba_id: MetaId | None = None  # legacy (pre-v5) field
    primary_waac_ids: list[MetaId] = Field(default_factory=list, max_length=50)
    is_on_biz_app: bool = False

    @model_validator(mode="after")
    def _fold_legacy_waba_id(self) -> EmbeddedSignupSessionInfo:
        if self.waba_id and self.waba_id not in self.messaging_account_ids:
            self.messaging_account_ids.append(self.waba_id)
        return self


SignupEvent = Literal[
    "FINISH",
    "FINISH_ONLY_WABA",
    "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING",
]


class OnboardingSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: UUID | None = Field(
        default=None, description="Set to reconnect an existing connection."
    )


class OnboardingSessionStarted(BaseModel):
    session_id: UUID
    connection_id: UUID
    state: str = Field(description="Send back unchanged with the result. Shown only once.")
    expires_at: datetime


class OnboardingComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Annotated[str, StringConstraints(min_length=16, max_length=200)]
    code: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    event: SignupEvent = "FINISH"
    session_info: EmbeddedSignupSessionInfo = Field(default_factory=EmbeddedSignupSessionInfo)


class OnboardingCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Annotated[str, StringConstraints(min_length=16, max_length=200)]
    reason: Literal["cancelled", "error"] = "cancelled"
    # Meta's ERROR event carries an error message; kept for support (trimmed).
    error_message: Annotated[str, StringConstraints(max_length=500)] | None = None
    current_step: Annotated[str, StringConstraints(max_length=100)] | None = None


class SignupConfig(BaseModel):
    """What the browser needs to open Embedded Signup. All public values: no secrets."""

    configured: bool
    mode: Literal["graph", "fake"]
    app_id: str | None
    config_id: str | None
    graph_api_version: str
    embedded_signup_version: str


# --- registry views (no token fields, ever) --------------------------------------------------


class PhoneNumberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    messaging_account_id: UUID
    meta_phone_number_id: str
    display_phone_number: str
    verified_name: str | None
    meta_status: str | None
    quality_rating: str | None
    platform_type: str | None
    messaging_limit_tier: str | None
    is_coexistence: bool
    max_messages_per_second: int | None
    status: AssetStatus
    sending_paused: bool
    coexistence_sync_state: SyncState
    coexistence_sync_deadline_at: datetime | None
    synced_at: datetime | None


class MessagingAccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    connection_id: UUID
    meta_waba_id: str
    name: str | None
    business_name: str | None = None
    status: AssetStatus
    webhook_verified_at: datetime | None
    assets_synced_at: datetime | None
    templates_synced_at: datetime | None
    last_sync_error: str | None
    phone_numbers: list[PhoneNumberRead] = Field(default_factory=list)


class ConnectionRead(BaseModel):
    id: UUID
    state: ConnectionState
    mode: ConnectionMode
    next_action: str
    is_working: bool = Field(description="A background step is running; poll for updates.")
    granted_scopes: list[str]
    token_expires_at: datetime | None
    token_last_validated_at: datetime | None
    last_error_code: str | None
    last_error_message: str | None
    created_at: datetime
    state_changed_at: datetime | None
    activated_at: datetime | None
    disconnected_at: datetime | None
    messaging_accounts: list[MessagingAccountRead]


class TemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    messaging_account_id: UUID
    meta_template_id: str
    name: str
    language: str
    category: str | None
    status: str | None
    quality_score: str | None
    parameter_format: str | None
    components: list[dict[str, object]]
    is_sendable: bool
    synced_at: datetime
    removed_at: datetime | None


class PhoneNumberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sending_paused: bool
