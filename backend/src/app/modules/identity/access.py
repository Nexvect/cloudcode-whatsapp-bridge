"""Who is calling, and what may they do here? Passed from routes into services.

``Principal``: an authenticated person (from the access token).
``OrgAccess``: that person acting inside ONE organization, with the permissions they have
there. Services take ``OrgAccess`` instead of a raw ``organization_id``, so there is no way to
call them for a tenant the caller was not authorized for.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.core.errors import PermissionDeniedError
from app.infrastructure.audit import AuditActor, AuditActorType
from app.modules.identity.models import OrganizationRole, PlatformRole
from app.modules.identity.permissions import (
    Permission,
    PlatformPermission,
    platform_permissions_for,
)


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: UUID
    email: str
    full_name: str
    session_family_id: UUID
    platform_roles: frozenset[PlatformRole]
    ip_address: str | None = None
    user_agent: str | None = None

    @property
    def platform_permissions(self) -> frozenset[PlatformPermission]:
        return platform_permissions_for(self.platform_roles)

    def audit_actor(self, *, as_platform: bool = False) -> AuditActor:
        return AuditActor(
            type=AuditActorType.PLATFORM_USER if as_platform else AuditActorType.USER,
            user_id=self.user_id,
            ip_address=self.ip_address,
            user_agent=self.user_agent,
        )


@dataclass(frozen=True, slots=True)
class OrgAccess:
    principal: Principal
    organization_id: UUID
    role: OrganizationRole | None  # None = acting through a platform permission, not membership
    permissions: frozenset[Permission]
    via_platform: bool = False

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions

    def require(self, permission: Permission) -> None:
        if not self.has(permission):
            raise PermissionDeniedError

    @property
    def audit_actor(self) -> AuditActor:
        return self.principal.audit_actor(as_platform=self.via_platform)
