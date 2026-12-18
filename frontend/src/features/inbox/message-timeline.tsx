"use client";

import { useMutationState, useQueryClient, type Mutation } from "@tanstack/react-query";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { QueryError } from "@/components/ui/query-error";
import {
  BubbleFrame,
  DaySeparator,
  EventLine,
  MessageBubble,
  NoteBubble,
  Ticks,
} from "@/features/inbox/bubbles";
import {
  inboxKeys,
  useHistory,
  useMessages,
  useNotes,
  type ConversationActions,
  type SendRequest,
} from "@/features/inbox/api";
import {
  buildTimeline,
  formatFileSize,
  groupTimeline,
  messageText,
  type TimelineRow,
} from "@/features/inbox/timeline";

/** Within this many pixels of the bottom counts as "at the latest message". */
const BOTTOM_SLACK = 48;

type PendingSend = Mutation<unknown, Error, SendRequest, unknown>;
type PendingNote = Mutation<unknown, Error, string, unknown>;

type Row =
  | TimelineRow
  | { kind: "pending-send"; key: string; mutation: PendingSend }
  | { kind: "pending-note"; key: string; mutation: PendingNote };

function pendingText({ content, file }: SendRequest): string {
  if (content.type === "text") return content.text;
  if (content.type === "media") return content.caption ?? "";
  return file ? "" : "Template message";
}

/**
 * The conversation's messages, notes and history, virtualised and anchored to the bottom:
 * new messages follow only when you are already at the latest one, otherwise "Jump to latest"
 * shows how many arrived. Scrolling to the top (or the button) loads older messages without
 * moving what you are reading. Sends and notes that the server has not answered yet show at
 * once from the mutation state (pattern A); a failed send keeps its text with a Retry that reuses
 * the same idempotency key.
 */
export function MessageTimeline({
  organizationId,
  conversationId,
  customerName,
  actions,
}: {
  organizationId: string;
  conversationId: string;
  customerName: string;
  actions: ConversationActions;
}) {
  const queryClient = useQueryClient();
  const messages = useMessages(organizationId, conversationId);
  const notes = useNotes(organizationId, conversationId);
  const history = useHistory(organizationId, conversationId);

  const sends = useMutationState({
    filters: {
      mutationKey: inboxKeys.send(organizationId, conversationId),
      predicate: (m) => m.state.status === "pending" || m.state.status === "error",
    },
    select: (m) => m as unknown as PendingSend,
  });
  const pendingNotes = useMutationState({
    filters: {
      mutationKey: inboxKeys.note(organizationId, conversationId),
      predicate: (m) => m.state.status === "pending",
    },
    select: (m) => m as unknown as PendingNote,
  });

  const allMessages = useMemo(
    () => messages.data?.pages.flatMap((page) => page.items) ?? [],
    [messages.data],
  );

  const rows = useMemo<Row[]>(() => {
    // A message can sit in two pages for a moment after a refetch; keep the first copy.
    const seen = new Set<string>();
    const unique = allMessages.filter((m) => !seen.has(m.id) && seen.add(m.id));
    const base: Row[] = groupTimeline(
      buildTimeline(unique, notes.data?.items ?? [], history.data?.items ?? []),
    );
    for (const mutation of sends) {
      base.push({ kind: "pending-send", key: `ps-${mutation.mutationId}`, mutation });
    }
    for (const mutation of pendingNotes) {
      base.push({ kind: "pending-note", key: `pn-${mutation.mutationId}`, mutation });
    }
    return base;
  }, [allMessages, notes.data, history.data, sends, pendingNotes]);

  const scrollRef = useRef<HTMLDivElement>(null);
  // The compiler skips memoising this component on purpose: the virtualizer's
  // functions change every render, and that is what keeps the rows fresh.
  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: (index) => (rows[index]?.kind === "day" ? 40 : 60),
    getItemKey: (index) => rows[index]?.key ?? index,
    overscan: 10,
    anchorTo: "end",
    followOnAppend: true,
    scrollEndThreshold: BOTTOM_SLACK,
  });

  // Open at the latest message.
  const loaded = messages.isSuccess;
  const openedAtEnd = useRef(false);
  useLayoutEffect(() => {
    if (loaded && rows.length > 0 && !openedAtEnd.current) {
      openedAtEnd.current = true;
      virtualizer.scrollToEnd();
    }
  }, [loaded, rows.length, virtualizer]);

  // Your own send always brings you to the bottom.
  const pendingCount = sends.filter((m) => m.state.status === "pending").length;
  const lastPending = useRef(0);
  useEffect(() => {
    if (pendingCount > lastPending.current) virtualizer.scrollToEnd();
    lastPending.current = pendingCount;
  }, [pendingCount, virtualizer]);

  // "Jump to latest" with the number of items that arrived while you were scrolled up.
  const [atBottom, setAtBottom] = useState(true);
  const [seenCount, setSeenCount] = useState(0);
  const unseen = atBottom ? 0 : Math.max(0, rows.length - seenCount);

  const { hasNextPage, isFetchingNextPage, fetchNextPage } = messages;
  function onScroll() {
    const element = scrollRef.current;
    if (!element) return;
    const distance = element.scrollHeight - element.scrollTop - element.clientHeight;
    const bottom = distance <= BOTTOM_SLACK;
    setAtBottom(bottom);
    if (bottom) setSeenCount(rows.length);
    if (element.scrollTop < 200 && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }

  // Announce new customer messages politely, once each (not every refetch).
  const newestInbound = useMemo(
    () => allMessages.find((message) => message.direction === "inbound"),
    [allMessages],
  );
  const [announcement, setAnnouncement] = useState("");
  const lastInbound = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (!loaded) return;
    const id = newestInbound?.id ?? null;
    if (lastInbound.current !== undefined && id && id !== lastInbound.current && newestInbound) {
      setAnnouncement(`New message from ${customerName}: ${messageText(newestInbound)}`);
    }
    lastInbound.current = id;
  }, [loaded, newestInbound, customerName]);

  function retry(mutation: PendingSend) {
    const variables = mutation.state.variables;
    queryClient.getMutationCache().remove(mutation);
    if (variables) actions.send.mutate(variables);
  }

  function discard(mutation: PendingSend) {
    queryClient.getMutationCache().remove(mutation);
  }

  function renderRow(row: Row) {
    switch (row.kind) {
      case "day":
        return <DaySeparator label={row.label} />;
      case "pending-note":
        return (
          <NoteBubble
            pending
            note={{
              body: row.mutation.state.variables ?? "",
              author_name: null,
              created_at: new Date(row.mutation.state.submittedAt).toISOString(),
            }}
          />
        );
      case "pending-send": {
        const { variables, status } = row.mutation.state;
        if (!variables) return null;
        const failed = status === "error";
        const text = pendingText(variables);
        return (
          <BubbleFrame outbound groupStart groupEnd failed={failed}>
            {variables.file ? (
              <p className="text-fg-muted mb-1 text-xs">
                {variables.file.name} · {formatFileSize(variables.file.size)}
              </p>
            ) : null}
            {text ? <p className="break-words whitespace-pre-wrap">{text}</p> : null}
            <span className="text-fg-muted float-right mt-1 ml-3 inline-flex items-center gap-1 text-[11px]">
              <Ticks tick={failed ? "failed" : "pending"} />
            </span>
            {failed ? (
              <div className="clear-both flex items-center gap-2 pt-1.5">
                <span className="text-danger-fg text-xs font-medium">Not sent.</span>
                <Button size="sm" variant="secondary" onClick={() => retry(row.mutation)}>
                  <RotateCcw aria-hidden="true" />
                  Retry
                </Button>
                <Button size="sm" variant="ghost" onClick={() => discard(row.mutation)}>
                  <Trash2 aria-hidden="true" />
                  Discard
                </Button>
              </div>
            ) : null}
          </BubbleFrame>
        );
      }
      case "item": {
        const { item } = row;
        if (item.kind === "event") return <EventLine event={item.event} />;
        if (item.kind === "note") return <NoteBubble note={item.note} />;
        return (
          <MessageBubble
            organizationId={organizationId}
            message={item.message}
            groupStart={row.groupStart}
            groupEnd={row.groupEnd}
          />
        );
      }
    }
  }

  if (messages.isPending) {
    return (
      <div className="flex-1 p-4">
        <SkeletonRows rows={6} />
      </div>
    );
  }

  const items = virtualizer.getVirtualItems();

  return (
    <div className="relative min-h-0 flex-1">
      <div
        ref={scrollRef}
        data-virtual-root=""
        onScroll={onScroll}
        aria-label="Messages"
        role="region"
        tabIndex={0}
        className="bg-subtle h-full overflow-y-auto overscroll-contain outline-none focus-visible:ring-2 focus-visible:ring-[var(--cc-ring)] focus-visible:ring-inset"
      >
        {messages.isError ? (
          <div className="p-4">
            <QueryError query={messages} what="messages" />
          </div>
        ) : null}
        {hasNextPage ? (
          <div className="flex justify-center pt-3">
            <Button
              size="sm"
              variant="secondary"
              busy={isFetchingNextPage}
              onClick={() => void fetchNextPage()}
            >
              Load older messages
            </Button>
          </div>
        ) : null}
        {rows.length === 0 ? (
          <p className="text-fg-muted p-10 text-center text-sm">No messages yet.</p>
        ) : (
          <ol
            aria-label="Timeline"
            className="relative w-full pt-3"
            style={{ height: virtualizer.getTotalSize() }}
          >
            {items.map((virtualRow) => {
              const row = rows[virtualRow.index];
              if (!row) return null;
              return (
                <li
                  key={virtualRow.key}
                  data-index={virtualRow.index}
                  ref={virtualizer.measureElement}
                  className="absolute top-0 left-0 w-full"
                  style={{ transform: `translateY(${virtualRow.start}px)` }}
                >
                  {renderRow(row)}
                </li>
              );
            })}
          </ol>
        )}
      </div>

      {!atBottom ? (
        <button
          type="button"
          onClick={() => virtualizer.scrollToEnd({ behavior: "smooth" })}
          className="bg-surface-raised text-fg border-line hover:bg-muted absolute right-4 bottom-4 flex h-9 items-center gap-1.5 rounded-full border px-3 text-sm font-medium shadow-md"
        >
          <ArrowDown aria-hidden="true" className="size-4" />
          {unseen > 0 ? `${unseen} new` : "Jump to latest"}
          {unseen > 0 ? <span className="sr-only">, jump to latest</span> : null}
        </button>
      ) : null}

      <div aria-live="polite" className="sr-only">
        {announcement}
      </div>
    </div>
  );
}
