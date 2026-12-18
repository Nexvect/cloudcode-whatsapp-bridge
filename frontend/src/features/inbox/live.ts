/**
 * Live inbox updates over Server-Sent Events.
 *
 * The browser's EventSource cannot send an Authorization header, so we first ask for a one-time
 * ticket (an ordinary authenticated POST) and open the stream with it. A hint carries no content,
 * only "something about conversation X changed", so all we do is refresh the inbox queries; the
 * normal API then decides what this person may see. Hints are best effort: queries also poll
 * slowly (`FALLBACK_POLL_MS`), so a missed hint only delays an update.
 */
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { inboxKeys, requestStreamTicket } from "@/features/inbox/api";
import { notificationKeys } from "@/features/notifications/api";
import { config } from "@/lib/config";
import { shouldDeferRefetch } from "@/lib/query/optimistic";

export type LiveState = "connecting" | "live" | "offline" | "stopped";

/** Wait before reconnecting: 1 s, 2 s, 4 s … up to 30 s, with a little jitter. */
export function reconnectDelay(attempt: number, random: () => number = Math.random): number {
  const base = Math.min(30_000, 1000 * 2 ** Math.max(0, attempt));
  return Math.round(base * (0.8 + 0.4 * random()));
}

export type Hint = { id: string; type: string; entity_id: string; ts: string };

export function parseHint(data: string): Hint | null {
  try {
    const value: unknown = JSON.parse(data);
    if (typeof value !== "object" || value === null) return null;
    const hint = value as Partial<Hint>;
    return typeof hint.type === "string" && typeof hint.entity_id === "string"
      ? (hint as Hint)
      : null;
  } catch {
    return null;
  }
}

/**
 * What a hint refreshes. A personal hint only touches the bell. While a conversation change of
 * yours is in flight (status, assignee, team, read, automations), the lists and conversation are
 * left alone: refetching now would flash the old value back, and the change refetches them
 * itself when it settles. Messages and notes are not touched by those changes, so they refresh.
 */
export function handleHint(queryClient: QueryClient, organizationId: string, hint: Hint) {
  if (hint.type === "notification.created") {
    // A mark-as-read is in flight: its own refetch comes when it settles, and refetching
    // now would flash the old unread count back for a moment.
    if (shouldDeferRefetch(queryClient, notificationKeys.all(organizationId))) return;
    void queryClient.invalidateQueries({ queryKey: notificationKeys.all(organizationId) });
    return;
  }
  if (shouldDeferRefetch(queryClient, inboxKeys.changes(organizationId))) {
    void queryClient.invalidateQueries({
      queryKey: inboxKeys.all(organizationId),
      predicate: (query) => {
        const last = query.queryKey[query.queryKey.length - 1];
        return last === "messages" || last === "notes";
      },
    });
    return;
  }
  void queryClient.invalidateQueries({ queryKey: inboxKeys.all(organizationId) });
}

export function useInboxLive(organizationId: string): LiveState {
  const queryClient = useQueryClient();
  // Tests and very old browsers have no EventSource: the slow poll still keeps the inbox fresh.
  const [state, setState] = useState<LiveState>(() =>
    typeof EventSource === "undefined" ? "offline" : "connecting",
  );

  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    let source: EventSource | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;
    let closed = false;

    const refresh = () =>
      queryClient.invalidateQueries({ queryKey: inboxKeys.all(organizationId) });

    const retryLater = () => {
      if (closed) return;
      setState("offline");
      timer = setTimeout(connect, reconnectDelay(attempt));
      attempt += 1;
    };

    async function connect() {
      if (closed) return;
      setState("connecting");
      let ticket: string;
      try {
        ticket = (await requestStreamTicket(organizationId)).ticket;
      } catch {
        retryLater();
        return;
      }
      if (closed) return;
      const url =
        `${config.apiBaseUrl}/api/v1/organizations/${organizationId}/inbox/stream` +
        `?ticket=${encodeURIComponent(ticket)}`;
      const stream = new EventSource(url, { withCredentials: true });
      source = stream;

      stream.addEventListener("ready", () => {
        attempt = 0;
        setState("live");
        void refresh(); // catch up on anything missed while disconnected
      });
      stream.addEventListener("hint", (event) => {
        const hint = parseHint((event as MessageEvent<string>).data);
        if (hint) handleHint(queryClient, organizationId, hint);
      });
      stream.addEventListener("end", (event) => {
        stream.close();
        const reason = parseEnd((event as MessageEvent<string>).data);
        if (reason === "access_revoked") {
          closed = true;
          setState("stopped");
          void refresh(); // the API now answers 404/403, which the page shows
          return;
        }
        attempt = 0;
        timer = setTimeout(connect, reconnectDelay(0));
      });
      // The ticket is single use, so the browser's own retry would fail: open a new stream.
      stream.onerror = () => {
        stream.close();
        retryLater();
      };
    }

    void connect();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      source?.close();
    };
  }, [organizationId, queryClient]);

  return state;
}

function parseEnd(data: string): string | null {
  try {
    const value: unknown = JSON.parse(data);
    if (typeof value === "object" && value !== null && "reason" in value) {
      const reason = (value as { reason: unknown }).reason;
      return typeof reason === "string" ? reason : null;
    }
  } catch {
    // ignore
  }
  return null;
}
