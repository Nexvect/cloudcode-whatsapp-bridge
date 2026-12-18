import type { Me, Membership, Permission, PlatformPermission } from "@/lib/auth/permissions";

/**
 * Main navigation. `ready: false` items are placeholders for upcoming phases.
 * An item with `permission` is shown only to members whose role grants it.
 */
export type NavItem = {
  label: string;
  href: string;
  ready: boolean;
  permission?: Permission;
  platformPermission?: PlatformPermission;
};

export const NAV_ITEMS: readonly NavItem[] = [
  { label: "Dashboard", href: "/", ready: true },
  { label: "Inbox", href: "/inbox/", ready: true, permission: "inbox.handle" },
  { label: "Contacts", href: "/contacts/", ready: true, permission: "contacts.read" },
  { label: "Bulk Messaging", href: "/bulk-messaging/", ready: true, permission: "bulk.manage" },
  { label: "Automations", href: "/automations/", ready: true, permission: "automation.read" },
  { label: "Reports", href: "/reports/", ready: true, permission: "reports.read" },
  { label: "Notifications", href: "/notifications/", ready: true },
  { label: "Settings", href: "/settings/", ready: true, permission: "organization.read" },
  {
    label: "Organizations",
    href: "/platform/organizations/",
    ready: true,
    platformPermission: "platform.organizations.read",
  },
  {
    label: "Operations",
    href: "/platform/operations/",
    ready: true,
    platformPermission: "platform.operations.read",
  },
  {
    label: "Platform audit",
    href: "/platform/audit/",
    ready: true,
    platformPermission: "platform.audit.read",
  },
  { label: "System status", href: "/status/", ready: true },
];

export function visibleNavItems(me: Me | null, membership: Membership | null): NavItem[] {
  return NAV_ITEMS.filter((item) => {
    if (item.platformPermission) {
      return me?.platform_permissions.includes(item.platformPermission) ?? false;
    }
    if (item.permission) return membership?.permissions.includes(item.permission) ?? false;
    return true;
  });
}

export const SETTINGS_SECTIONS: readonly {
  label: string;
  href: string;
  permission?: Permission;
}[] = [
  { label: "Organization", href: "/settings/organization/", permission: "organization.read" },
  { label: "Users", href: "/settings/users/", permission: "users.read" },
  { label: "Teams", href: "/settings/teams/", permission: "teams.read" },
  { label: "WhatsApp accounts", href: "/settings/whatsapp/", permission: "meta_accounts.read" },
  { label: "Audit log", href: "/settings/audit/", permission: "audit.read" },
  { label: "Support access", href: "/settings/support-access/", permission: "audit.read" },
  { label: "My security", href: "/settings/security/" },
];
