/**
 * Pure helpers over the `/me` response. The UI uses them only to HIDE things a user cannot do;
 * the backend still checks every request. Hiding a button is convenience, not security.
 */
import type { Schemas } from "@/lib/api/client";

export type Me = Schemas["MeResponse"];
export type Membership = Schemas["MembershipSummary"];
export type Permission = Schemas["Permission"];
export type PlatformPermission = Schemas["PlatformPermission"];

/** The membership to show: the remembered one if it is still valid, otherwise the first. */
export function pickMembership(me: Me, preferredOrgId: string | null): Membership | null {
  const preferred = me.memberships.find((m) => m.organization_id === preferredOrgId);
  return preferred ?? me.memberships[0] ?? null;
}

export function hasPermission(membership: Membership | null, permission: Permission): boolean {
  return membership?.permissions.includes(permission) ?? false;
}

export function hasPlatformPermission(me: Me | null, permission: PlatformPermission): boolean {
  return me?.platform_permissions.includes(permission) ?? false;
}

export const ROLE_LABELS: Record<Schemas["OrganizationRole"], string> = {
  client_admin: "Admin",
  client_manager: "Manager",
  agent: "Agent",
};
