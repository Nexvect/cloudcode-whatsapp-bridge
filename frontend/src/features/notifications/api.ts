import { useInfiniteQuery, useQuery, type InfiniteData } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";
import { useOptimisticMutation } from "@/lib/query/optimistic";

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

type ListData = InfiniteData<Page<Notification>, string | null>;

/** Mark notifications read in every cached list (both the "all" and the "unread only" view). */
function markInLists(data: unknown, isTarget: (item: Notification) => boolean): unknown {
  const lists = data as ListData;
  if (!lists?.pages) return data;
  const now = new Date().toISOString();
  return {
    ...lists,
    pages: lists.pages.map((page) => ({
      ...page,
      items: page.items.map((item) =>
        isTarget(item) && !item.read_at ? { ...item, read_at: now } : item,
      ),
    })),
  };
}

function lowerUnread(data: unknown, by: number | "all"): unknown {
  const count = data as Schemas["UnreadCountRead"] | undefined;
  if (!count) return data;
  return { unread: by === "all" ? 0 : Math.max(0, count.unread - by) };
}

/**
 * Mark read / mark all read, optimistically: the bell count and the lists change at once and
 * roll back (with an error toast) if the server refuses. Call `markRead` only for unread items.
 */
export function useNotificationMutations(organizationId: string) {
  const mutationKey = notificationKeys.all(organizationId);
  const listsKey = [organizationId, "notifications", "list"] as const;
  return {
    markRead: useOptimisticMutation({
      mutationKey,
      errorTitle: "Could not mark the notification as read",
      mutationFn: (notificationId: string) =>
        apiFetch<Notification>(`${base(organizationId)}/${notificationId}/read`, {
          method: "POST",
        }),
      changes: (notificationId) => [
        { queryKey: listsKey, update: (data) => markInLists(data, (n) => n.id === notificationId) },
        {
          queryKey: notificationKeys.unread(organizationId),
          update: (data) => lowerUnread(data, 1),
        },
      ],
    }),
    markAllRead: useOptimisticMutation({
      mutationKey,
      errorTitle: "Could not mark all as read",
      mutationFn: () =>
        apiFetch<Schemas["MarkedReadRead"]>(`${base(organizationId)}/read-all`, {
          method: "POST",
        }),
      changes: () => [
        { queryKey: listsKey, update: (data) => markInLists(data, () => true) },
        {
          queryKey: notificationKeys.unread(organizationId),
          update: (data) => lowerUnread(data, "all"),
        },
      ],
    }),
  };
}

export function usePreferences(organizationId: string) {
  return useQuery({
    queryKey: notificationKeys.preferences(organizationId),
    queryFn: () => apiFetch<NotificationPreference[]>(`${base(organizationId)}/preferences`),
  });
}

/**
 * Save the preferences optimistically: a switch flips at once and flips back with an error toast
 * if saving fails. Saves run one after another, each with the full list.
 */
export function useSavePreferences(organizationId: string) {
  return useOptimisticMutation({
    mutationKey: notificationKeys.preferences(organizationId),
    scope: `notification-preferences:${organizationId}`,
    errorTitle: "Could not save your notification settings",
    mutationFn: (preferences: NotificationPreference[]) =>
      apiFetch<NotificationPreference[]>(`${base(organizationId)}/preferences`, {
        method: "PUT",
        json: { preferences },
      }),
    changes: (preferences) => [
      { queryKey: notificationKeys.preferences(organizationId), update: () => preferences },
    ],
  });
}
