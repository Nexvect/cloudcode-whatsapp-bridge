"use client";

import { useVirtualizer } from "@tanstack/react-virtual";
import { Inbox as InboxIcon } from "lucide-react";
import Link from "next/link";
import { useRef } from "react";

import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { SkeletonRows } from "@/components/ui/skeleton";
import type { Conversation, useConversations } from "@/features/inbox/api";
import { customerName, STATUS_LABELS } from "@/features/inbox/conversation-view";
import { formatListTime } from "@/features/inbox/timeline";
import { conversationQuery } from "@/features/inbox/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { usePrefetch } from "@/lib/query/prefetch";

const ROW_HEIGHT = 76;

const STATUS_DOT: Record<Conversation["status"], string> = {
  open: "bg-success-fg",
  pending: "bg-warning-fg",
  resolved: "bg-fg-subtle",
};

/**
 * The conversation list, virtualised so thousands of rows scroll smoothly. Reaching the end
 * (or the button there) loads the next page by cursor.
 */
export function ConversationList({
  query,
  items,
  selectedId,
  emptyTitle,
}: {
  query: ReturnType<typeof useConversations>;
  items: Conversation[];
  selectedId: string | null;
  emptyTitle: string;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  // The compiler skips memoising this component on purpose: the virtualizer's
  // functions change every render, and that is what keeps the rows fresh.
  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_HEIGHT,
    getItemKey: (index) => items[index]?.id ?? index,
    overscan: 8,
  });

  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;
  function onScroll() {
    const element = scrollRef.current;
    if (!element || !hasNextPage || isFetchingNextPage) return;
    if (element.scrollHeight - element.scrollTop - element.clientHeight < ROW_HEIGHT * 4) {
      void fetchNextPage();
    }
  }

  if (query.isPending) {
    return (
      <div className="p-4">
        <SkeletonRows rows={8} />
      </div>
    );
  }
  if (query.isError) {
    return (
      <div className="p-4">
        <QueryError query={query} what="conversations" />
      </div>
    );
  }
  if (items.length === 0) {
    return (
      <div className="p-4">
        <EmptyState icon={InboxIcon} title={emptyTitle}>
          New WhatsApp messages land here as they arrive.
        </EmptyState>
      </div>
    );
  }

  return (
    <div
      ref={scrollRef}
      data-virtual-root=""
      onScroll={onScroll}
      className="min-h-0 flex-1 overflow-y-auto overscroll-contain"
    >
      <ul
        aria-label="Conversations"
        className="relative w-full"
        style={{ height: virtualizer.getTotalSize() }}
      >
        {virtualizer.getVirtualItems().map((row) => {
          const conversation = items[row.index];
          if (!conversation) return null;
          return (
            <li
              key={row.key}
              data-index={row.index}
              className="absolute top-0 left-0 w-full"
              style={{ height: row.size, transform: `translateY(${row.start}px)` }}
            >
              <ConversationRow
                conversation={conversation}
                selected={conversation.id === selectedId}
              />
            </li>
          );
        })}
      </ul>
      {hasNextPage ? (
        <div className="flex justify-center p-3">
          <Button
            size="sm"
            variant="secondary"
            busy={isFetchingNextPage}
            onClick={() => void fetchNextPage()}
          >
            Load more
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function ConversationRow({
  conversation,
  selected,
}: {
  conversation: Conversation;
  selected: boolean;
}) {
  const { organizationId } = useAuth();
  const prefetch = usePrefetch();
  const name = customerName(conversation);
  const unread = conversation.unread_count > 0;
  return (
    <Link
      href={`/inbox/?id=${conversation.id}`}
      {...(organizationId ? prefetch(conversationQuery(organizationId, conversation.id)) : {})}
      aria-current={selected ? "page" : undefined}
      className={cn(
        "border-line-subtle flex h-full items-center gap-3 border-b px-3 transition-colors duration-100",
        "focus-visible:ring-ring outline-none focus-visible:ring-2 focus-visible:ring-inset",
        selected ? "bg-muted" : "hover:bg-subtle",
      )}
    >
      <span className="relative">
        <Avatar name={name} size="lg" />
        <span
          aria-hidden="true"
          className={cn(
            "ring-surface absolute right-0 bottom-0 size-2.5 rounded-full ring-2",
            STATUS_DOT[conversation.status],
          )}
        />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline gap-2">
          <span className={cn("flex-1 truncate text-sm", unread ? "font-semibold" : "font-medium")}>
            {name}
          </span>
          <time
            dateTime={conversation.last_message_at ?? undefined}
            className={cn(
              "shrink-0 text-xs tabular-nums",
              unread ? "text-whatsapp font-medium" : "text-fg-muted",
            )}
          >
            {formatListTime(conversation.last_message_at)}
          </time>
        </span>
        <span className="mt-0.5 flex items-center gap-2">
          <span
            className={cn(
              "flex-1 truncate text-sm",
              unread ? "text-fg-secondary" : "text-fg-muted",
            )}
          >
            {conversation.last_message_preview ?? ""}
          </span>
          {unread ? (
            <span
              aria-label={`${conversation.unread_count} unread`}
              className="bg-whatsapp text-on-whatsapp flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full px-1.5 text-[11px] font-semibold tabular-nums"
            >
              {conversation.unread_count}
            </span>
          ) : conversation.assignee_name ? (
            <span title={`Assigned to ${conversation.assignee_name}`}>
              <Avatar name={conversation.assignee_name} size="sm" />
            </span>
          ) : null}
        </span>
        <span className="sr-only">
          {`, ${STATUS_LABELS[conversation.status]}, ${conversation.team_name ?? "no team"}, ${
            conversation.assignee_name ? `assigned to ${conversation.assignee_name}` : "unassigned"
          }`}
        </span>
      </span>
    </Link>
  );
}
