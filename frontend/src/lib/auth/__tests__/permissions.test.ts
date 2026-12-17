import { describe, expect, it } from "vitest";

import { visibleNavItems } from "@/components/app-shell/navigation";
import { hasPermission, pickMembership, type Me, type Membership } from "@/lib/auth/permissions";

const membership = (id: string, permissions: Membership["permissions"]): Membership => ({
  organization_id: id,
  organization_name: `Org ${id}`,
  organization_slug: `org-${id}`,
  role: "agent",
  permissions,
});

const me = (memberships: Membership[], platform: Me["platform_permissions"] = []): Me => ({
  user: { id: "u1", email: "a@example.com", full_name: "A", status: "active", mfa_enabled: false },
  platform_roles: platform.length ? ["platform_super_admin"] : [],
  platform_permissions: platform,
  memberships,
});

describe("pickMembership", () => {
  const user = me([membership("a", []), membership("b", [])]);

  it("uses the remembered organization when the user is still a member", () => {
    expect(pickMembership(user, "b")?.organization_id).toBe("b");
  });

  it("falls back to the first one when the remembered organization is gone", () => {
    expect(pickMembership(user, "removed")?.organization_id).toBe("a");
  });

  it("returns null for a user without memberships", () => {
    expect(pickMembership(me([]), null)).toBeNull();
  });
});

describe("role-aware navigation", () => {
  it("shows only what an agent may use", () => {
    const agent = membership("a", ["organization.read", "inbox.handle", "contacts.read"]);
    const labels = visibleNavItems(me([agent]), agent).map((item) => item.label);
    expect(labels).toContain("Inbox");
    expect(labels).toContain("Settings");
    expect(labels).not.toContain("Bulk Messaging");
    expect(labels).not.toContain("Organizations");
    expect(hasPermission(agent, "users.manage")).toBe(false);
  });

  it("shows the platform page only to platform users", () => {
    const labels = visibleNavItems(me([], ["platform.organizations.read"]), null).map(
      (i) => i.label,
    );
    expect(labels).toContain("Organizations");
    expect(labels).not.toContain("Settings");
  });
});
