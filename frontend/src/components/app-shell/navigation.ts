/** Main navigation. `ready: false` items are placeholders for upcoming work packages. */
export type NavItem = { label: string; href: string; ready: boolean };

export const NAV_ITEMS: readonly NavItem[] = [
  { label: "Dashboard", href: "/", ready: true },
  { label: "Inbox", href: "/inbox/", ready: false },
  { label: "Contacts", href: "/contacts/", ready: false },
  { label: "Bulk Messaging", href: "/bulk-messaging/", ready: false },
  { label: "Automations", href: "/automations/", ready: false },
  { label: "Reports", href: "/reports/", ready: false },
  { label: "Settings", href: "/settings/", ready: false },
  { label: "System status", href: "/status/", ready: true },
];
