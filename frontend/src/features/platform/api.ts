import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";

export type Overview = Schemas["OverviewRead"];
export type OrganizationHealth = Schemas["OrganizationHealthRead"];
export type PhoneNumberHealth = Schemas["PhoneNumberHealthRead"];
export type OutboxEvent = Schemas["OutboxEventRead"];
export type WebhookEvent = Schemas["WebhookEventRead"];
export type SupportGrant = Schemas["SupportGrantRead"];
export type AuditEvent = Schemas["AuditEventRead"];
export type OrganizationStatus = Schemas["OrganizationStatusSet"]["status"];

type Page<T> = { items: T[]; next_cursor?: string | null };

const OPS = "/api/v1/platform/operations";

export const platformKeys = {
  all: ["platform"] as const,
  overview: ["platform", "overview"] as const,
  health: ["platform", "health"] as const,
  numbers: (organizationId: string) => ["platform", "numbers", organizationId] as const,
  outbox: ["platform", "outbox"] as const,
  webhooks: ["platform", "webhooks"] as const,
  grants: ["platform", "support-access"] as const,
  audit: (query: string) => ["platform", "audit", query] as const,
};

export function useOverview() {
  return useQuery({
    queryKey: platformKeys.overview,
    queryFn: () => apiFetch<Overview>(`${OPS}/overview`),
    refetchInterval: 30_000,
  });
}

export function useOrganizationHealth() {
  return useQuery({
    queryKey: platformKeys.health,
    queryFn: () => apiFetch<Page<OrganizationHealth>>(`${OPS}/organizations?limit=200`),
  });
}

export function useOrganizationNumbers(organizationId: string, enabled: boolean) {
  return useQuery({
    queryKey: platformKeys.numbers(organizationId),
    queryFn: () =>
      apiFetch<PhoneNumberHealth[]>(`${OPS}/organizations/${organizationId}/phone-numbers`),
    enabled,
  });
}

export function useDeadEvents() {
  return useQuery({
    queryKey: platformKeys.outbox,
    queryFn: () => apiFetch<Page<OutboxEvent>>(`${OPS}/outbox-events?status=dead&limit=100`),
  });
}

export function useReviewWebhooks() {
  return useQuery({
    queryKey: platformKeys.webhooks,
    queryFn: () => apiFetch<Page<WebhookEvent>>(`${OPS}/webhook-events?limit=100`),
  });
}

export function useOperationsMutations() {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: platformKeys.all });
  return {
    replay: useMutation({
      mutationFn: (eventId: string) =>
        apiFetch<OutboxEvent>(`${OPS}/outbox-events/${eventId}/replay`, { method: "POST" }),
      onSuccess: refresh,
    }),
    reprocess: useMutation({
      mutationFn: (eventId: string) =>
        apiFetch<WebhookEvent>(`${OPS}/webhook-events/${eventId}/reprocess`, { method: "POST" }),
      onSuccess: refresh,
    }),
    pauseNumber: useMutation({
      mutationFn: (args: { organizationId: string; numberId: string; reason: string }) =>
        apiFetch<PhoneNumberHealth>(
          `${OPS}/organizations/${args.organizationId}/phone-numbers/${args.numberId}/pause`,
          { method: "PUT", json: { reason: args.reason } },
        ),
      onSuccess: refresh,
    }),
    setOrganizationStatus: useMutation({
      mutationFn: (args: { organizationId: string; status: OrganizationStatus; reason: string }) =>
        apiFetch<Schemas["OrganizationRead"]>(
          `${OPS}/organizations/${args.organizationId}/status`,
          {
            method: "PUT",
            json: { status: args.status, reason: args.reason },
          },
        ),
      onSuccess: refresh,
    }),
    resumeNumber: useMutation({
      mutationFn: (args: { organizationId: string; numberId: string }) =>
        apiFetch<PhoneNumberHealth>(
          `${OPS}/organizations/${args.organizationId}/phone-numbers/${args.numberId}/pause`,
          { method: "DELETE" },
        ),
      onSuccess: refresh,
    }),
  };
}

export function useMySupportGrants() {
  return useQuery({
    queryKey: platformKeys.grants,
    queryFn: () => apiFetch<SupportGrant[]>("/api/v1/platform/support-access"),
  });
}

export function useSupportGrantMutations() {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: platformKeys.grants });
  return {
    open: useMutation({
      mutationFn: (body: Schemas["SupportGrantCreate"]) =>
        apiFetch<SupportGrant>("/api/v1/platform/support-access", { method: "POST", json: body }),
      onSuccess: refresh,
    }),
    end: useMutation({
      mutationFn: (grant: SupportGrant) =>
        apiFetch<SupportGrant>(
          `/api/v1/platform/support-access/organizations/${grant.organization_id}/${grant.id}/end`,
          { method: "POST" },
        ),
      onSuccess: refresh,
    }),
  };
}

export function usePlatformAudit(query: string) {
  return useQuery({
    queryKey: platformKeys.audit(query),
    queryFn: () => apiFetch<Page<AuditEvent>>(`/api/v1/platform/audit-events?${query}`),
  });
}

/** Turn the audit search form into query parameters, leaving out empty fields. */
export function auditQuery(fields: Record<string, string>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(fields)) {
    const trimmed = value.trim();
    if (trimmed) params.set(key, trimmed);
  }
  params.set("limit", "100");
  return params.toString();
}
