"use client";

/**
 * Who is signed in, for the whole app.
 *
 *   page load ──► no token in memory ──► POST /auth/refresh (HttpOnly cookie) ──► GET /me
 *                                         │ 401: nobody signed in   ──► status "signed_out"
 *
 * `/me` is cached by React Query under ["me"]. Signing in, out or switching organization only
 * updates that cache, and every component reading `useAuth()` re-renders.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { logout } from "@/features/auth/api";
import { apiFetch, ApiError } from "@/lib/api/client";
import {
  hasPermission,
  pickMembership,
  type Me,
  type Membership,
  type Permission,
} from "@/lib/auth/permissions";
import {
  getAccessToken,
  onSessionEnded,
  refreshAccessToken,
  setAccessToken,
} from "@/lib/auth/session";

export const ME_QUERY_KEY = ["me"] as const;
const ORG_STORAGE_KEY = "cc.currentOrganizationId"; // not a secret: just a UI preference

type AuthState = {
  status: "loading" | "signed_in" | "signed_out";
  me: Me | null;
  membership: Membership | null;
  organizationId: string | null;
  can: (permission: Permission) => boolean;
  switchOrganization: (organizationId: string) => void;
  completeSignIn: (accessToken: string) => Promise<void>;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

async function loadMe(): Promise<Me | null> {
  if (!getAccessToken() && !(await refreshAccessToken())) return null;
  try {
    return await apiFetch<Me>("/api/v1/me");
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

function readStoredOrg(): string | null {
  return typeof window === "undefined" ? null : window.localStorage.getItem(ORG_STORAGE_KEY);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const meQuery = useQuery({ queryKey: ME_QUERY_KEY, queryFn: loadMe, staleTime: 60_000 });
  const [preferredOrgId, setPreferredOrgId] = useState<string | null>(readStoredOrg);

  // A request elsewhere found the session dead (revoked, expired): forget the user.
  useEffect(
    () =>
      onSessionEnded(() => {
        queryClient.setQueryData(ME_QUERY_KEY, null);
      }),
    [queryClient],
  );

  const me = meQuery.data ?? null;
  const membership = me ? pickMembership(me, preferredOrgId) : null;

  const switchOrganization = useCallback(
    (organizationId: string) => {
      window.localStorage.setItem(ORG_STORAGE_KEY, organizationId);
      setPreferredOrgId(organizationId);
      // Cached lists belong to the old organization; drop them (but keep /me).
      queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_QUERY_KEY[0] });
    },
    [queryClient],
  );

  const completeSignIn = useCallback(
    async (accessToken: string) => {
      setAccessToken(accessToken);
      await queryClient.fetchQuery({ queryKey: ME_QUERY_KEY, queryFn: loadMe, staleTime: 0 });
    },
    [queryClient],
  );

  const signOut = useCallback(async () => {
    try {
      await logout();
    } finally {
      setAccessToken(null);
      queryClient.clear(); // no data from this user may survive for the next one
      queryClient.setQueryData(ME_QUERY_KEY, null);
    }
  }, [queryClient]);

  const value = useMemo<AuthState>(
    () => ({
      status: meQuery.isPending ? "loading" : me ? "signed_in" : "signed_out",
      me,
      membership,
      organizationId: membership?.organization_id ?? null,
      can: (permission) => hasPermission(membership, permission),
      switchOrganization,
      completeSignIn,
      signOut,
    }),
    [meQuery.isPending, me, membership, switchOrganization, completeSignIn, signOut],
  );

  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthState {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth() must be used inside <AuthProvider>");
  return value;
}

/** For pages inside the guarded layout: the organization is known to exist. */
export function useOrganization(): { organizationId: string; membership: Membership } | null {
  const { organizationId, membership } = useAuth();
  return organizationId && membership ? { organizationId, membership } : null;
}
