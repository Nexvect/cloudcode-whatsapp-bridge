"""The permission catalogue and role → permission mapping (spec section 19.3).

Why code and not database tables? The mapping changes only when the code changes (a new
feature needs a new permission), so it is versioned, reviewed and tested with the code, and
needs no migration or cache. Configurable custom roles per customer would need tables; see
ADR 0008 for when we would add them.

Backend checks are the real control. The frontend receives the same list (``GET /me``) only to
hide buttons a user cannot use.

Some permissions are SCOPED: a manager with ``teams.members.manage`` may only change members of
teams they manage. Services enforce the scope; the permission only opens the door.
"""

from __future__ import annotations

from enum import StrEnum

from app.modules.identity.models import OrganizationRole, PlatformRole


class Permission(StrEnum):
    ORGANIZATION_READ = "organization.read"
    ORGANIZATION_UPDATE = "organization.update"
    USERS_READ = "users.read"
    USERS_MANAGE = "users.manage"
    TEAMS_READ = "teams.read"
    TEAMS_MANAGE = "teams.manage"
    TEAM_MEMBERS_MANAGE = "teams.members.manage"  # scoped to managed teams for managers
    AUDIT_READ = "audit.read"
    META_ACCOUNTS_READ = "meta_accounts.read"
    META_ACCOUNTS_MANAGE = "meta_accounts.manage"
    CONTACTS_READ = "contacts.read"
    CONTACTS_MANAGE = "contacts.manage"
    INBOX_HANDLE = "inbox.handle"
    # Every conversation of the organization, and deciding about sends with an unknown outcome.
    # Agents and managers get team-scoped inbox access in Phase 6.
    INBOX_SUPERVISE = "inbox.supervise"
    BULK_MANAGE = "bulk.manage"
    BULK_REPORTS_READ = "bulk.reports.read"
    AUTOMATION_READ = "automation.read"
    AUTOMATION_MANAGE = "automation.manage"
    REPORTS_READ = "reports.read"


class PlatformPermission(StrEnum):
    ORGANIZATIONS_READ = "platform.organizations.read"
    ORGANIZATIONS_MANAGE = "platform.organizations.manage"
    ORGANIZATION_USERS_MANAGE = "platform.organization_users.manage"
    OUTBOUND_PAUSE = "platform.outbound.pause"  # kill switches (spec section 24.4)


_ALL = frozenset(Permission)

ROLE_PERMISSIONS: dict[OrganizationRole, frozenset[Permission]] = {
    OrganizationRole.ADMIN: _ALL,
    OrganizationRole.MANAGER: frozenset(
        {
            Permission.ORGANIZATION_READ,
            Permission.USERS_READ,
            Permission.TEAMS_READ,
            Permission.TEAM_MEMBERS_MANAGE,
            Permission.META_ACCOUNTS_READ,
            Permission.CONTACTS_READ,
            Permission.CONTACTS_MANAGE,
            Permission.INBOX_HANDLE,
            Permission.BULK_MANAGE,
            Permission.BULK_REPORTS_READ,
            Permission.AUTOMATION_READ,
            Permission.AUTOMATION_MANAGE,
            Permission.REPORTS_READ,
        }
    ),
    OrganizationRole.AGENT: frozenset(
        {
            Permission.ORGANIZATION_READ,
            Permission.TEAMS_READ,
            Permission.CONTACTS_READ,
            Permission.INBOX_HANDLE,
            Permission.AUTOMATION_READ,
        }
    ),
}

PLATFORM_ROLE_PERMISSIONS: dict[PlatformRole, frozenset[PlatformPermission]] = {
    PlatformRole.SUPER_ADMIN: frozenset(PlatformPermission),
    PlatformRole.ADMIN_SUPPORT: frozenset({PlatformPermission.ORGANIZATIONS_READ}),
}


def permissions_for(role: OrganizationRole) -> frozenset[Permission]:
    return ROLE_PERMISSIONS[role]


def platform_permissions_for(roles: frozenset[PlatformRole]) -> frozenset[PlatformPermission]:
    granted: set[PlatformPermission] = set()
    for role in roles:
        granted |= PLATFORM_ROLE_PERMISSIONS[role]
    return frozenset(granted)
