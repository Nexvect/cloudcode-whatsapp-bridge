"""Identity module: users, authentication, sessions, MFA, memberships, roles and permissions.

PUBLIC interface: other modules import only what is listed here. Most of them need just the
authorization dependencies, e.g.::

    from app.modules.identity import OrgAccess, Permission, require_org_access
"""

from app.modules.identity.access import OrgAccess, Principal
from app.modules.identity.dependencies import (
    CurrentPrincipal,
    MembershipServiceDep,
    require_org_access,
    require_platform_permission,
)
from app.modules.identity.directory import UserSummary, is_organization_member, user_summaries
from app.modules.identity.events import INVITATION_CREATED, PASSWORD_RESET_REQUESTED
from app.modules.identity.models import (
    MembershipStatus,
    OrganizationRole,
    PlatformRole,
    UserStatus,
)
from app.modules.identity.permissions import Permission, PlatformPermission

__all__ = [
    "INVITATION_CREATED",
    "PASSWORD_RESET_REQUESTED",
    "CurrentPrincipal",
    "MembershipServiceDep",
    "MembershipStatus",
    "OrgAccess",
    "OrganizationRole",
    "Permission",
    "PlatformPermission",
    "PlatformRole",
    "Principal",
    "UserStatus",
    "UserSummary",
    "is_organization_member",
    "require_org_access",
    "require_platform_permission",
    "user_summaries",
]
