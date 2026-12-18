import {
  Activity,
  Bell,
  Building2,
  Contact,
  Gauge,
  House,
  Inbox,
  type LucideIcon,
  Megaphone,
  ScrollText,
  Settings,
  Workflow,
  ChartColumn,
} from "lucide-react";

import type { Me, Membership, Permission, PlatformPermission } from "@/lib/auth/permissions";

export type NavGroup = "workspace" | "organization" | "platform";

export const NAV_GROUP_LABELS: Record<NavGroup, string> = {
  workspace: "Workspace",
  organization: "Organization",
  platform: "Platform",
};

/**
 * Main navigation, used by the sidebar and the command palette. `ready: false` items are
 * placeholders for upcoming phases. An item with `permission` is shown only to members whose
 * role grants it.
 */
export type NavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  group: NavGroup;
  ready: boolean;
  permission?: Permission;
  platformPermission?: PlatformPermission;
  /** Extra words the command palette matches on. */
  keywords?: string;
};

export const NAV_ITEMS: readonly NavItem[] = [
  { label: "Dashboard", href: "/", icon: House, group: "workspace", ready: true, keywords: "home" },
  {
    label: "Inbox",
    href: "/inbox/",
    icon: Inbox,
    group: "workspace",
    ready: true,
    permission: "inbox.handle",
    keywords: "conversations chats messages",
  },
  {
    label: "Contacts",
    href: "/contacts/",
    icon: Contact,
    group: "workspace",
    ready: true,
    permission: "contacts.read",
    keywords: "people customers",
  },
  {
    label: "Bulk messaging",
    href: "/bulk-messaging/",
    icon: Megaphone,
    group: "workspace",
    ready: true,
    permission: "bulk.manage",
    keywords: "broadcast campaigns jobs runs",
  },
  {
    label: "Automations",
    href: "/automations/",
    icon: Workflow,
    group: "workspace",
    ready: true,
    permission: "automation.read",
    keywords: "rules",
  },
  {
    label: "Reports",
    href: "/reports/",
    icon: ChartColumn,
    group: "workspace",
    ready: true,
    permission: "reports.read",
    keywords: "analytics stats",
  },
  { label: "Notifications", href: "/notifications/", icon: Bell, group: "workspace", ready: true },
  {
    label: "Settings",
    href: "/settings/",
    icon: Settings,
    group: "organization",
    ready: true,
    permission: "organization.read",
  },
  {
    label: "System status",
    href: "/status/",
    icon: Activity,
    group: "organization",
    ready: true,
    keywords: "health",
  },
  {
    label: "Organizations",
    href: "/platform/organizations/",
    icon: Building2,
    group: "platform",
    ready: true,
    platformPermission: "platform.organizations.read",
  },
  {
    label: "Operations",
    href: "/platform/operations/",
    icon: Gauge,
    group: "platform",
    ready: true,
    platformPermission: "platform.operations.read",
    keywords: "queues dlq kill switch",
  },
  {
    label: "Platform audit",
    href: "/platform/audit/",
    icon: ScrollText,
    group: "platform",
    ready: true,
    platformPermission: "platform.audit.read",
  },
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

export function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname.startsWith(href.replace(/\/$/, ""));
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

/** Browser tab titles for every signed-in route (the pages are client components). */
export const ROUTE_TITLES: Record<string, string> = {
  "/": "Dashboard",
  "/inbox/": "Inbox",
  "/contacts/": "Contacts",
  "/contacts/view/": "Contact",
  "/contacts/import/": "Import contacts",
  "/contacts/fields/": "Fields and tags",
  "/contacts/duplicates/": "Duplicate contacts",
  "/bulk-messaging/": "Bulk messaging",
  "/bulk-messaging/edit/": "Edit bulk message",
  "/bulk-messaging/run/": "Bulk run",
  "/bulk-messaging/runs/": "Bulk run history",
  "/automations/": "Automations",
  "/automations/edit/": "Edit automation",
  "/automations/log/": "Automation log",
  "/reports/": "Reports",
  "/notifications/": "Notifications",
  "/status/": "System status",
  "/settings/": "Settings",
  "/settings/organization/": "Organization settings",
  "/settings/users/": "Users",
  "/settings/teams/": "Teams",
  "/settings/whatsapp/": "WhatsApp accounts",
  "/settings/audit/": "Audit log",
  "/settings/support-access/": "Support access",
  "/settings/security/": "My security",
  "/platform/organizations/": "Organizations",
  "/platform/operations/": "Operations",
  "/platform/audit/": "Platform audit",
};

export function routeTitle(pathname: string): string | null {
  const normalized = pathname.endsWith("/") ? pathname : `${pathname}/`;
  return ROUTE_TITLES[normalized] ?? null;
}
