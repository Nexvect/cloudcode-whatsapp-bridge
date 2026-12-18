"use client";

/**
 * One live updates stream for the whole signed-in app, not only the inbox page.
 *
 * The stream already carries "you have a new notification" hints, but it used to open only while
 * the inbox page was on screen, so everywhere else the bell waited for its once-a-minute poll.
 * Opening it here, once, makes the bell update the moment a notification is created on any page,
 * and the inbox reads the same connection's state instead of opening a second one.
 *
 * The stream needs the inbox permission. People without it keep the poll.
 */
import { createContext, useContext, type ReactNode } from "react";

import { useInboxLive, type LiveState } from "@/features/inbox/live";
import { useAuth } from "@/lib/auth/auth-provider";

const LiveContext = createContext<LiveState | null>(null);

function Stream({ organizationId, children }: { organizationId: string; children: ReactNode }) {
  const state = useInboxLive(organizationId);
  return <LiveContext.Provider value={state}>{children}</LiveContext.Provider>;
}

export function LiveProvider({ children }: { children: ReactNode }) {
  const { organizationId, can } = useAuth();
  if (!organizationId || !can("inbox.handle")) return <>{children}</>;
  // Keyed by organization, so switching organizations closes one stream and opens the next.
  return (
    <Stream key={organizationId} organizationId={organizationId}>
      {children}
    </Stream>
  );
}

/** The live connection's state; "offline" when there is no stream (no permission, or tests). */
export function useLiveState(): LiveState {
  return useContext(LiveContext) ?? "offline";
}
