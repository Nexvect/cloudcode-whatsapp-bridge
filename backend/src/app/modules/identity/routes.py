"""HTTP endpoints: authentication (``/auth``), current user (``/me``), organization members.

Cookies set here:
    cc_refresh  HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth   (JavaScript cannot read)
    cc_csrf     Secure; SameSite=Strict; Path=/                          (JavaScript CAN read)

CSRF defence for the cookie-authenticated endpoints (refresh, logout), in two layers:
1. SameSite=Strict: browsers do not attach the cookie to requests started by other sites.
2. Double submit: the request must also carry ``X-CSRF-Token`` equal to the ``cc_csrf``
   cookie. Another site cannot read our cookies, so it cannot produce the header.
All other endpoints use ``Authorization: Bearer``, which a browser never adds on its own,
so they are not exposed to CSRF at all.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, Query, Response, status

from app.core.config import Settings
from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.core.time import utcnow
from app.infrastructure.crypto import constant_time_equals, new_token
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.infrastructure.web.request_meta import ClientMeta
from app.modules.identity.access import OrgAccess
from app.modules.identity.auth_service import IssuedSession
from app.modules.identity.dependencies import (
    AuthServiceDep,
    Box,
    CurrentPrincipal,
    MembershipServiceDep,
    require_org_access,
)
from app.modules.identity.exceptions import CsrfCheckFailedError
from app.modules.identity.me import build_me
from app.modules.identity.mfa import MfaService
from app.modules.identity.models import MembershipStatus
from app.modules.identity.permissions import Permission, PlatformPermission
from app.modules.identity.repository import UserRepository
from app.modules.identity.schemas import (
    AcceptInvitationRequest,
    AcceptInvitationResult,
    AccessTokenResponse,
    ForgotPasswordRequest,
    InviteMemberRequest,
    LoginRequest,
    LoginResult,
    MemberRead,
    MeResponse,
    MfaConfirmRequest,
    MfaDisableRequest,
    MfaSetupResponse,
    MfaVerifyRequest,
    RecoveryCodesResponse,
    ResetPasswordRequest,
    UpdateMemberRequest,
)

REFRESH_COOKIE = "cc_refresh"
CSRF_COOKIE = "cc_csrf"
CSRF_HEADER = "X-CSRF-Token"
_REFRESH_COOKIE_PATH = "/api/v1/auth"

auth_router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(tags=["auth"])
members_router = APIRouter(prefix="/organizations/{organization_id}/users", tags=["members"])


# --- cookie helpers ---------------------------------------------------------------------------


def _set_session_cookies(response: Response, issued: IssuedSession, settings: Settings) -> None:
    # max_age (seconds) rather than an absolute date: no time zone handling, no clock format.
    max_age = max(0, int((issued.refresh_expires_at - utcnow()).total_seconds()))
    response.set_cookie(
        REFRESH_COOKIE,
        issued.refresh_token,
        max_age=max_age,
        httponly=True,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.auth_cookie_secure,
        samesite="strict",
    )
    response.set_cookie(
        CSRF_COOKIE,
        new_token(16),
        max_age=max_age,
        httponly=False,
        path="/",
        secure=settings.auth_cookie_secure,
        samesite="strict",
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=_REFRESH_COOKIE_PATH,
        secure=settings.auth_cookie_secure,
        httponly=True,
        samesite="strict",
    )
    response.delete_cookie(
        CSRF_COOKIE, path="/", secure=settings.auth_cookie_secure, samesite="strict"
    )


def _check_csrf(cookie_value: str | None, header_value: str | None) -> None:
    if not cookie_value or not header_value or not constant_time_equals(cookie_value, header_value):
        raise CsrfCheckFailedError


RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]
CsrfCookie = Annotated[str | None, Cookie(alias=CSRF_COOKIE)]
CsrfHeader = Annotated[str | None, Header(alias=CSRF_HEADER)]


def _token_response(issued: IssuedSession) -> AccessTokenResponse:
    return AccessTokenResponse(access_token=issued.access_token, expires_in=issued.expires_in)


# --- authentication ---------------------------------------------------------------------------


@auth_router.post("/login", summary="Sign in with email and password")
def login(
    body: LoginRequest,
    response: Response,
    auth: AuthServiceDep,
    meta: ClientMeta,
    settings: AppSettings,
) -> LoginResult:
    outcome = auth.login(body.email, body.password, meta)
    if outcome.session is None:
        return LoginResult(mfa_required=True, mfa_token=outcome.mfa_token)
    _set_session_cookies(response, outcome.session, settings)
    return LoginResult(
        mfa_required=False,
        access_token=outcome.session.access_token,
        expires_in=outcome.session.expires_in,
    )


@auth_router.post("/mfa/verify", summary="Second login step: TOTP or recovery code")
def verify_mfa(
    body: MfaVerifyRequest,
    response: Response,
    auth: AuthServiceDep,
    meta: ClientMeta,
    settings: AppSettings,
) -> AccessTokenResponse:
    issued = auth.complete_mfa(
        body.mfa_token, code=body.code, recovery_code=body.recovery_code, meta=meta
    )
    _set_session_cookies(response, issued, settings)
    return _token_response(issued)


@auth_router.post("/refresh", summary="Rotate the refresh cookie and get a new access token")
def refresh(
    response: Response,
    auth: AuthServiceDep,
    meta: ClientMeta,
    settings: AppSettings,
    refresh_cookie: RefreshCookie = None,
    csrf_cookie: CsrfCookie = None,
    csrf_header: CsrfHeader = None,
) -> AccessTokenResponse:
    _check_csrf(csrf_cookie, csrf_header)
    issued = auth.refresh(refresh_cookie, meta)
    _set_session_cookies(response, issued, settings)
    return _token_response(issued)


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="End this session")
def logout(
    response: Response,
    auth: AuthServiceDep,
    meta: ClientMeta,
    settings: AppSettings,
    refresh_cookie: RefreshCookie = None,
    csrf_cookie: CsrfCookie = None,
    csrf_header: CsrfHeader = None,
) -> None:
    _check_csrf(csrf_cookie, csrf_header)
    auth.logout(refresh_cookie, meta)
    _clear_session_cookies(response, settings)


@auth_router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Email a reset link (always 202, whether or not the email exists)",
)
def forgot_password(body: ForgotPasswordRequest, auth: AuthServiceDep, meta: ClientMeta) -> None:
    auth.request_password_reset(body.email, meta)


@auth_router.post(
    "/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Set a new password with the emailed token (signs out every session)",
)
def reset_password(body: ResetPasswordRequest, auth: AuthServiceDep, meta: ClientMeta) -> None:
    auth.reset_password(body.token, body.new_password, meta)


@auth_router.post("/accept-invitation", summary="Join an organization from an invitation link")
def accept_invitation(
    body: AcceptInvitationRequest, auth: AuthServiceDep, meta: ClientMeta
) -> AcceptInvitationResult:
    organization_id, email = auth.accept_invitation(
        body.token, full_name=body.full_name, password=body.password, meta=meta
    )
    return AcceptInvitationResult(organization_id=organization_id, email=email)


# --- MFA enrollment (signed-in user) ----------------------------------------------------------


def _mfa(session: DbSession, settings: AppSettings, box: Box) -> MfaService:
    return MfaService(session, settings, box)


MfaServiceDep = Annotated[MfaService, Depends(_mfa)]


@auth_router.post("/mfa/setup", summary="Start authenticator-app enrollment")
def start_mfa_setup(
    principal: CurrentPrincipal, mfa: MfaServiceDep, session: DbSession
) -> MfaSetupResponse:
    user = UserRepository(session).get(principal.user_id)
    assert user is not None  # noqa: S101  # authenticated principals always have a user
    secret, uri = mfa.start_setup(user)
    return MfaSetupResponse(secret=secret, otpauth_uri=uri)


@auth_router.post("/mfa/setup/confirm", summary="Confirm enrollment; returns recovery codes ONCE")
def confirm_mfa_setup(
    body: MfaConfirmRequest, principal: CurrentPrincipal, mfa: MfaServiceDep, session: DbSession
) -> RecoveryCodesResponse:
    user = UserRepository(session).get(principal.user_id)
    assert user is not None  # noqa: S101
    codes = mfa.confirm_setup(user, body.code, principal.audit_actor())
    return RecoveryCodesResponse(recovery_codes=codes)


@auth_router.post(
    "/mfa/disable",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Turn off MFA (needs password + current code; signs out all sessions)",
)
def disable_mfa(
    body: MfaDisableRequest, principal: CurrentPrincipal, mfa: MfaServiceDep, session: DbSession
) -> None:
    user = UserRepository(session).get(principal.user_id)
    assert user is not None  # noqa: S101
    mfa.disable(user, password=body.password, code=body.code, actor=principal.audit_actor())


@me_router.get("/me", summary="Current user, organizations and effective permissions")
def me(principal: CurrentPrincipal, session: DbSession, settings: AppSettings) -> MeResponse:
    return build_me(session, settings, principal)


# --- organization members ---------------------------------------------------------------------

MembersRead = Annotated[OrgAccess, Depends(require_org_access(Permission.USERS_READ))]
MembersManage = Annotated[
    OrgAccess,
    Depends(
        require_org_access(
            Permission.USERS_MANAGE,
            platform_permission=PlatformPermission.ORGANIZATION_USERS_MANAGE,
        )
    ),
]


@members_router.get("", summary="List members")
def list_members(
    access: MembersRead,
    service: MembershipServiceDep,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    after: UUID | None = None,
) -> Page[MemberRead]:
    return service.list_members(access, PageParams(limit=limit, after=after))


@members_router.post("", status_code=status.HTTP_201_CREATED, summary="Invite a member")
def invite_member(
    body: InviteMemberRequest, access: MembersManage, service: MembershipServiceDep
) -> MemberRead:
    return service.invite(access, body)


@members_router.patch("/{user_id}", summary="Change role or (re)activate a member")
def update_member(
    user_id: UUID, body: UpdateMemberRequest, access: MembersManage, service: MembershipServiceDep
) -> MemberRead:
    return service.update(access, user_id, body)


@members_router.delete(
    "/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Deactivate a membership"
)
def deactivate_member(user_id: UUID, access: MembersManage, service: MembershipServiceDep) -> None:
    service.update(access, user_id, UpdateMemberRequest(status=MembershipStatus.DEACTIVATED))
