import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";

export type Notification = Schemas["NotificationRead"];
export type NotificationPreference = Schemas["NotificationPreferenceRead"];
export type NotificationKind = Notification["kind"];

type Page<T> = { items: T[]; next_cursor?: string | null };

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}/notifications`;

export const notificationKeys = {
  all: (id: string) => [id, "notifications"] as const,
  unread: (id: string) => [id, "notifications", "unread"] as const,
  list: (id: string, unreadOnly: boolean) => [id, "notifications", "list", unreadOnly] as const,
  preferences: (id: string) => [id, "notifications", "preferences"] as const,
};

export const KIND_LABELS: Record<NotificationKind, string> = {
  "conversation.assigned": "A conversation is assigned to me",
  "automation.notify": "An automation asks for my attention",
  "bulk.run_auto_paused": "A bulk run is paused automatically",
  "connection.needs_attention": "The WhatsApp connection needs attention",
};

/** Polled once a minute, and refreshed whenever the user reads something. */
export function useUnreadCount(organizationId: string | null) {
  return useQuery({
    queryKey: notificationKeys.unread(organizationId ?? ""),
    queryFn: () =>
      apiFetch<Schemas["UnreadCountRead"]>(`${base(organizationId ?? "")}/unread-count`),
    enabled: Boolean(organizationId),
    refetchInterval: 60_000,
  });
}

export function useNotifications(organizationId: string, unreadOnly: boolean) {
  return useInfiniteQuery({
    queryKey: notificationKeys.list(organizationId, unreadOnly),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: "50" });
      if (unreadOnly) params.set("unread", "true");
      if (pageParam) params.set("before", pageParam);
      return apiFetch<Page<Notification>>(`${base(organizationId)}?${params.toString()}`);
    },
    getNextPageParam: (page) => page.next_cursor ?? null,
  });
}

export function useNotificationMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: notificationKeys.all(organizationId) });
  return {
    markRead: useMutation({
      mutationFn: (notificationId: string) =>
        apiFetch<Notification>(`${base(organizationId)}/${notificationId}/read`, {
          method: "POST",
        }),
      onSuccess: refresh,
    }),
    markAllRead: useMutation({
      mutationFn: () =>
        apiFetch<Schemas["MarkedReadRead"]>(`${base(organizationId)}/read-all`, {
          method: "POST",
        }),
      onSuccess: refresh,
    }),
  };
}

export function usePreferences(organizationId: string) {
  return useQuery({
    queryKey: notificationKeys.preferences(organizationId),
    queryFn: () => apiFetch<NotificationPreference[]>(`${base(organizationId)}/preferences`),
  });
}

export function useSavePreferences(organizationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (preferences: NotificationPreference[]) =>
      apiFetch<NotificationPreference[]>(`${base(organizationId)}/preferences`, {
        method: "PUT",
        json: { preferences },
      }),
    onSuccess: (saved) =>
      queryClient.setQueryData(notificationKeys.preferences(organizationId), saved),
  });
}
