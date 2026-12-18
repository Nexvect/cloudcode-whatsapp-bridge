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
from app.modules.identity.directory import (
    UserSummary,
    active_member_role,
    active_members,
    is_organization_member,
    members_with_permission,
    session_family_active,
    user_summaries,
)
from app.modules.identity.events import INVITATION_CREATED, PASSWORD_RESET_REQUESTED
from app.modules.identity.models import (
    MembershipStatus,
    OrganizationRole,
    PlatformRole,
    SupportAccessGrant,
    UserStatus,
)
from app.modules.identity.permissions import Permission, PlatformPermission, permissions_for
from app.modules.identity.secrets import rotate_secrets
from app.modules.identity.support_access import (
    SupportGrantNotFoundError,
    end_grant,
    list_organization_grants,
    list_user_grants,
    open_grant,
)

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
    "SupportAccessGrant",
    "SupportGrantNotFoundError",
    "UserStatus",
    "UserSummary",
    "active_member_role",
    "active_members",
    "end_grant",
    "is_organization_member",
    "list_organization_grants",
    "list_user_grants",
    "members_with_permission",
    "open_grant",
    "permissions_for",
    "require_org_access",
    "require_platform_permission",
    "rotate_secrets",
    "session_family_active",
    "user_summaries",
]
