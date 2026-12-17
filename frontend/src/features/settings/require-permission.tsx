"use client";

import type { ReactNode } from "react";

import { PermissionDenied } from "@/components/ui/page";
import { useAuth } from "@/lib/auth/auth-provider";
import type { Permission } from "@/lib/auth/permissions";

/** Render `children(organizationId)` only for members whose role grants `permission`. */
export function RequirePermission({
  permission,
  what,
  children,
}: {
  permission: Permission;
  what: string;
  children: (organizationId: string) => ReactNode;
}) {
  const { organizationId, can } = useAuth();
  if (!organizationId) {
    return <PermissionDenied what={`${what} (you are not a member of any organization)`} />;
  }
  if (!can(permission)) return <PermissionDenied what={what} />;
  return children(organizationId);
}
