"""FastAPI dependencies: "who is calling?" and "may they do this, in this organization?".

Usage in any module's routes:

    MembersRead = Annotated[OrgAccess, Depends(require_org_access(Permission.USERS_READ))]

    @router.get("/organizations/{organization_id}/users")
    def list_users(access: MembersRead, ...): ...

The organization comes from the URL path, never from the request body, and is checked against
the caller's membership on EVERY request (spec section 23.1).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import AuthenticationRequiredError, NotFoundError, PermissionDeniedError
from app.db.tenancy import bind_tenant
from app.infrastructure.crypto import SecretBox, get_secret_box
from app.infrastructure.rate_limit import RateLimiter, get_rate_limiter
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.infrastructure.web.request_meta import ClientMeta
from app.modules.identity.access import OrgAccess, Principal
from app.modules.identity.auth_service import AuthService
from app.modules.identity.membership_service import MembershipService
from app.modules.identity.models import MembershipStatus
from app.modules.identity.permissions import (
    SUPPORT_READ_PERMISSIONS,
    Permission,
    PlatformPermission,
    permissions_for,
)
from app.modules.identity.repository import MembershipRepository
from app.modules.identity.support_access import active_grant
from app.modules.organizations import OrganizationService, OrganizationStatus

# Methods that only read. Support access never covers anything else.
_SAFE_METHODS = frozenset({"GET", "HEAD"})

# auto_error=False: we raise our own error so the response has the standard error shape.
_bearer = HTTPBearer(auto_error=False, description="Access token from /api/v1/auth/login")

Box = Annotated[SecretBox, Depends(get_secret_box)]
Limiter = Annotated[RateLimiter, Depends(get_rate_limiter)]


def get_auth_service(
    session: DbSession, settings: AppSettings, limiter: Limiter, box: Box
) -> AuthService:
    return AuthService(session, settings, limiter, box)


def get_membership_service(
    session: DbSession, settings: AppSettings, box: Box
) -> MembershipService:
    return MembershipService(session, settings, box)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
MembershipServiceDep = Annotated[MembershipService, Depends(get_membership_service)]


def get_current_principal(
    auth: AuthServiceDep,
    meta: ClientMeta,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationRequiredError
    return auth.authenticate(credentials.credentials, meta)


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]


def require_platform_permission(permission: PlatformPermission) -> Callable[..., Principal]:
    def dependency(principal: CurrentPrincipal) -> Principal:
        if permission not in principal.platform_permissions:
            raise PermissionDeniedError
        return principal

    return dependency


def _resolve_org_access(
    session: Session,
    settings: AppSettings,
    principal: Principal,
    organization_id: UUID,
    permission: Permission,
    platform_permission: PlatformPermission | None,
    method: str = "GET",
) -> OrgAccess:
    organization = OrganizationService(session, settings).find_organization(organization_id)
    if organization is None:
        raise NotFoundError
    bind_tenant(session, organization_id)  # RLS: this request now acts for this tenant only
    membership = MembershipRepository(session, organization_id).get_for_user(principal.user_id)
    is_member = (
        membership is not None
        and membership.status is MembershipStatus.ACTIVE
        and organization.status is OrganizationStatus.ACTIVE
    )

    if is_member and membership is not None:
        granted = permissions_for(membership.role)
        if permission in granted:
            return OrgAccess(
                principal=principal,
                organization_id=organization_id,
                role=membership.role,
                permissions=granted,
            )
    if platform_permission is not None and platform_permission in principal.platform_permissions:
        # Platform staff acting on a customer's organization: allowed for this permission
        # only, and audited as a platform action.
        return OrgAccess(
            principal=principal,
            organization_id=organization_id,
            role=None,
            permissions=frozenset({permission}),
            via_platform=True,
        )
    if (
        method in _SAFE_METHODS
        and permission in SUPPORT_READ_PERMISSIONS
        and PlatformPermission.SUPPORT_ACCESS in principal.platform_permissions
        and active_grant(session, organization_id, principal.user_id) is not None
    ):
        # An open support access grant: read-only, for this request only, audited as platform.
        return OrgAccess(
            principal=principal,
            organization_id=organization_id,
            role=None,
            permissions=SUPPORT_READ_PERMISSIONS,
            via_platform=True,
        )
    if is_member:
        raise PermissionDeniedError
    # Not a member: answer "not found", so outsiders cannot even confirm the org exists.
    raise NotFoundError


def require_org_access(
    permission: Permission, *, platform_permission: PlatformPermission | None = None
) -> Callable[..., OrgAccess]:
    def dependency(
        organization_id: Annotated[UUID, Path()],
        principal: CurrentPrincipal,
        session: DbSession,
        settings: AppSettings,
        request: Request,
    ) -> OrgAccess:
        return _resolve_org_access(
            session,
            settings,
            principal,
            organization_id,
            permission,
            platform_permission,
            request.method,
        )

    return dependency
