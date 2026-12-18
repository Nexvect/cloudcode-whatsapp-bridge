/**
 * Organization-scoped data for the Settings pages.
 *
 * Every query key starts with the organization ID: when the user switches organization, the
 * keys change, so data from one organization can never be shown inside another one.
 */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";
import { useOptimisticMutation } from "@/lib/query/optimistic";

export type Member = Schemas["MemberRead"];
export type Team = Schemas["TeamRead"];
export type TeamMember = Schemas["TeamMemberRead"];
export type AuditEvent = Schemas["AuditEventRead"];
export type Organization = Schemas["OrganizationRead"];

const org = (organizationId: string) => `/api/v1/organizations/${organizationId}`;

export const keys = {
  organization: (id: string) => [id, "organization"] as const,
  members: (id: string) => [id, "members"] as const,
  teams: (id: string) => [id, "teams"] as const,
  teamMembers: (id: string, teamId: string) => [id, "teams", teamId, "members"] as const,
  audit: (id: string) => [id, "audit"] as const,
};

/* ── Organization ─────────────────────────────────────────────────────────── */

export function useOrganizationDetails(organizationId: string) {
  return useQuery({
    queryKey: keys.organization(organizationId),
    queryFn: () => apiFetch<Organization>(org(organizationId)),
  });
}

/** Saves the name and time zone; the page shows them at once (pattern B) and rolls back on error. */
export function useUpdateOrganization(organizationId: string) {
  const queryClient = useQueryClient();
  return useOptimisticMutation({
    mutationKey: [organizationId, "organization", "update"],
    scope: `${organizationId}-organization`,
    errorTitle: "Could not save the organization",
    mutationFn: (body: Schemas["OrganizationUpdate"]) =>
      apiFetch<Organization>(org(organizationId), { method: "PATCH", json: body }),
    changes: (body) => [
      {
        queryKey: keys.organization(organizationId),
        update: (data) => (data ? { ...(data as Organization), ...body } : data),
      },
    ],
    onSuccess: (updated) => {
      queryClient.setQueryData(keys.organization(organizationId), updated);
      // The organization name is also shown in the top bar, which reads /me.
      void queryClient.invalidateQueries({ queryKey: ["me"] });
    },
  });
}

/* ── Members ──────────────────────────────────────────────────────────────── */

export function useMembers(organizationId: string) {
  return useInfiniteQuery({
    queryKey: keys.members(organizationId),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      apiFetch<Schemas["Page_MemberRead_"]>(
        `${org(organizationId)}/users?limit=100${pageParam ? `&after=${pageParam}` : ""}`,
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
    select: (data) => data.pages.flatMap((page) => page.items),
  });
}

export function useMemberMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: keys.members(organizationId) });
  return {
    invite: useMutation({
      mutationFn: (body: Schemas["InviteMemberRequest"]) =>
        apiFetch<Member>(`${org(organizationId)}/users`, { method: "POST", json: body }),
      onSuccess: refresh,
    }),
    update: useMutation({
      mutationFn: ({ userId, ...body }: Schemas["UpdateMemberRequest"] & { userId: string }) =>
        apiFetch<Member>(`${org(organizationId)}/users/${userId}`, { method: "PATCH", json: body }),
      onSuccess: refresh,
    }),
    deactivate: useMutation({
      mutationFn: (userId: string) =>
        apiFetch<void>(`${org(organizationId)}/users/${userId}`, { method: "DELETE" }),
      onSuccess: refresh,
    }),
  };
}

/* ── Teams ────────────────────────────────────────────────────────────────── */

export function useTeams(organizationId: string) {
  return useQuery({
    queryKey: keys.teams(organizationId),
    queryFn: () => apiFetch<Team[]>(`${org(organizationId)}/teams`),
  });
}

export function useTeamMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: keys.teams(organizationId) });
  return {
    create: useMutation({
      mutationFn: (body: Schemas["TeamCreate"]) =>
        apiFetch<Team>(`${org(organizationId)}/teams`, { method: "POST", json: body }),
      onSuccess: refresh,
    }),
    update: useMutation({
      mutationFn: ({ teamId, ...body }: Schemas["TeamUpdate"] & { teamId: string }) =>
        apiFetch<Team>(`${org(organizationId)}/teams/${teamId}`, { method: "PATCH", json: body }),
      onSuccess: refresh,
    }),
    archive: useMutation({
      mutationFn: (teamId: string) =>
        apiFetch<void>(`${org(organizationId)}/teams/${teamId}`, { method: "DELETE" }),
      onSuccess: refresh,
    }),
  };
}

/**
 * Renames a team at once in the list (pattern B). If the server says no, the old name comes
 * back with an error toast.
 */
export function useRenameTeam(organizationId: string) {
  return useOptimisticMutation({
    mutationKey: [organizationId, "teams", "rename"],
    errorTitle: "Couldn't rename the team",
    mutationFn: ({ teamId, name }: { teamId: string; name: string }) =>
      apiFetch<Team>(`${org(organizationId)}/teams/${teamId}`, {
        method: "PATCH",
        json: { name },
      }),
    changes: ({ teamId, name }) => [
      {
        queryKey: keys.teams(organizationId),
        update: (data) =>
          Array.isArray(data)
            ? (data as Team[]).map((team) => (team.id === teamId ? { ...team, name } : team))
            : data,
      },
    ],
  });
}

export function useTeamMembers(organizationId: string, teamId: string) {
  return useQuery({
    queryKey: keys.teamMembers(organizationId, teamId),
    queryFn: () => apiFetch<TeamMember[]>(`${org(organizationId)}/teams/${teamId}/members`),
  });
}

export function useTeamMemberMutations(organizationId: string, teamId: string) {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: keys.teamMembers(organizationId, teamId) });
  const base = `${org(organizationId)}/teams/${teamId}/members`;
  return {
    add: useMutation({
      mutationFn: (body: Schemas["TeamMemberAdd"]) =>
        apiFetch<TeamMember>(base, { method: "POST", json: body }),
      onSuccess: refresh,
    }),
    remove: useMutation({
      mutationFn: (userId: string) => apiFetch<void>(`${base}/${userId}`, { method: "DELETE" }),
      onSuccess: refresh,
    }),
  };
}

/* ── Audit log ────────────────────────────────────────────────────────────── */

export function useAuditEvents(organizationId: string) {
  return useInfiniteQuery({
    queryKey: keys.audit(organizationId),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      apiFetch<Schemas["Page_AuditEventRead_"]>(
        `${org(organizationId)}/audit-events?limit=50${pageParam ? `&before=${pageParam}` : ""}`,
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
    select: (data) => data.pages.flatMap((page) => page.items),
  });
}
