import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";

export type Connection = Schemas["ConnectionRead"];
export type PhoneNumber = Schemas["PhoneNumberRead"];
export type Template = Schemas["TemplateRead"];
export type SignupConfig = Schemas["SignupConfig"];

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}/whatsapp`;

export const whatsappKeys = {
  connections: (id: string) => [id, "whatsapp", "connections"] as const,
  templates: (id: string) => [id, "whatsapp", "templates"] as const,
  config: (id: string) => [id, "whatsapp", "signup-config"] as const,
};

export function useSignupConfig(organizationId: string, enabled: boolean) {
  return useQuery({
    queryKey: whatsappKeys.config(organizationId),
    queryFn: () => apiFetch<SignupConfig>(`${base(organizationId)}/signup-config`),
    enabled,
    staleTime: Infinity,
  });
}

export function useConnections(organizationId: string) {
  return useQuery({
    queryKey: whatsappKeys.connections(organizationId),
    queryFn: () => apiFetch<Connection[]>(`${base(organizationId)}/connections`),
    // While a connection is being set up in the background, check every 2 seconds.
    refetchInterval: (query) =>
      query.state.data?.some((connection) => connection.is_working) ? 2000 : false,
  });
}

export function useTemplates(organizationId: string) {
  return useQuery({
    queryKey: whatsappKeys.templates(organizationId),
    queryFn: () => apiFetch<Template[]>(`${base(organizationId)}/templates`),
  });
}

export function useWhatsAppMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: [organizationId, "whatsapp"] });
  const url = base(organizationId);
  return {
    start: useMutation({
      mutationFn: (connectionId?: string) =>
        apiFetch<Schemas["OnboardingSessionStarted"]>(`${url}/onboarding-sessions`, {
          method: "POST",
          json: connectionId ? { connection_id: connectionId } : {},
        }),
    }),
    complete: useMutation({
      mutationFn: ({ sessionId, ...body }: Schemas["OnboardingComplete"] & { sessionId: string }) =>
        apiFetch<Connection>(`${url}/onboarding-sessions/${sessionId}/complete`, {
          method: "POST",
          json: body,
        }),
      onSettled: refresh,
    }),
    cancel: useMutation({
      mutationFn: ({ sessionId, ...body }: Schemas["OnboardingCancel"] & { sessionId: string }) =>
        apiFetch<void>(`${url}/onboarding-sessions/${sessionId}/cancel`, {
          method: "POST",
          json: body,
        }),
      onSettled: refresh,
    }),
    revalidate: useMutation({
      mutationFn: (connectionId: string) =>
        apiFetch<Connection>(`${url}/connections/${connectionId}/revalidate`, { method: "POST" }),
      onSettled: refresh,
    }),
    disconnect: useMutation({
      mutationFn: (connectionId: string) =>
        apiFetch<void>(`${url}/connections/${connectionId}`, { method: "DELETE" }),
      onSettled: refresh,
    }),
    pause: useMutation({
      mutationFn: ({ phoneId, paused }: { phoneId: string; paused: boolean }) =>
        apiFetch<PhoneNumber>(`${url}/phone-numbers/${phoneId}`, {
          method: "PATCH",
          json: { sending_paused: paused },
        }),
      onSettled: refresh,
    }),
    syncTemplates: useMutation({
      mutationFn: (messagingAccountId: string) =>
        apiFetch<void>(`${url}/messaging-accounts/${messagingAccountId}/templates/sync`, {
          method: "POST",
        }),
      // The sync runs in the background; look again shortly.
      onSuccess: () => setTimeout(() => void refresh(), 3000),
    }),
  };
}
