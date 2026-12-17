"""Request and response models for identity endpoints.

Input models use ``extra="forbid"``: unknown fields are rejected, so a client cannot sneak in
``"role": "client_admin"`` or ``"status": "active"`` where we did not ask for it
(mass assignment, spec section 23.3).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.modules.identity.models import (
    MembershipStatus,
    OrganizationRole,
    PlatformRole,
    UserStatus,
)
from app.modules.identity.passwords import MAX_PASSWORD_LENGTH
from app.modules.identity.permissions import Permission, PlatformPermission


def _normalise_email(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


EmailAddress = Annotated[
    str,
    BeforeValidator(_normalise_email),
    StringConstraints(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]
Password = Annotated[str, StringConstraints(min_length=1, max_length=MAX_PASSWORD_LENGTH)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
OneTimeToken = Annotated[str, StringConstraints(min_length=16, max_length=200)]
SignedToken = Annotated[str, StringConstraints(min_length=16, max_length=4096)]  # a JWT
TotpCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]
RecoveryCode = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, min_length=8, max_length=32)
]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- authentication ---------------------------------------------------------------------------


class LoginRequest(_Input):
    email: EmailAddress
    password: Password


class LoginResult(BaseModel):
    """Either a finished login (access token) or step 2 is needed (``mfa_token``)."""

    mfa_required: bool
    access_token: str | None = None
    token_type: Literal["bearer"] = "bearer"  # noqa: S105  # OAuth token type, not a secret
    expires_in: int | None = None
    mfa_token: str | None = None


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105  # OAuth token type, not a secret
    expires_in: int


class MfaVerifyRequest(_Input):
    mfa_token: SignedToken
    code: TotpCode | None = None
    recovery_code: RecoveryCode | None = None

    @model_validator(mode="after")
    def _exactly_one_factor(self) -> Self:
        if (self.code is None) == (self.recovery_code is None):
            msg = "Provide either a code or a recovery_code."
            raise ValueError(msg)
        return self


class MfaSetupResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MfaConfirmRequest(_Input):
    code: TotpCode


class RecoveryCodesResponse(BaseModel):
    recovery_codes: list[str] = Field(description="Shown ONCE. Store them somewhere safe.")


class MfaDisableRequest(_Input):
    password: Password
    code: TotpCode


class ForgotPasswordRequest(_Input):
    email: EmailAddress


class ResetPasswordRequest(_Input):
    token: OneTimeToken
    new_password: Password


class AcceptInvitationRequest(_Input):
    token: OneTimeToken
    full_name: FullName | None = None
    password: Password | None = Field(
        default=None, description="Required when the invited person has no account yet."
    )


class AcceptInvitationResult(BaseModel):
    organization_id: UUID
    email: str


# --- current user -----------------------------------------------------------------------------


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str
    status: UserStatus
    mfa_enabled: bool


class MembershipSummary(BaseModel):
    organization_id: UUID
    organization_name: str
    organization_slug: str
    role: OrganizationRole
    permissions: list[Permission]


class MeResponse(BaseModel):
    user: UserRead
    platform_roles: list[PlatformRole]
    platform_permissions: list[PlatformPermission]
    memberships: list[MembershipSummary]


# --- organization members ---------------------------------------------------------------------


class MemberRead(BaseModel):
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role: OrganizationRole
    status: MembershipStatus
    mfa_enabled: bool
    invited_at: datetime
    accepted_at: datetime | None


class InviteMemberRequest(_Input):
    email: EmailAddress
    full_name: FullName
    role: OrganizationRole


class UpdateMemberRequest(_Input):
    role: OrganizationRole | None = None
    status: Literal[MembershipStatus.ACTIVE, MembershipStatus.DEACTIVATED] | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if self.role is None and self.status is None:
            msg = "Provide role and/or status."
            raise ValueError(msg)
        return self
