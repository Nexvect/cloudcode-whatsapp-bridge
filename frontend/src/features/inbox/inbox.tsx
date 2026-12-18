"use client";

import { Keyboard, MessagesSquare, MessageCircle, SlidersHorizontal } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useMemo, useState } from "react";

import type { Command } from "@/components/app-shell/command-palette";
import { usePageCommands } from "@/components/app-shell/page-commands";
import { Button } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { SelectField } from "@/components/ui/form";
import { Kbd } from "@/components/ui/kbd";
import { Popover } from "@/components/ui/popover";
import { Tabs } from "@/components/ui/tabs";
import { Tooltip } from "@/components/ui/tooltip";
import { useConversations, type ConversationStatus, type InboxFilters } from "@/features/inbox/api";
import { ConversationList } from "@/features/inbox/conversation-list";
import { ConversationView, customerName, STATUS_LABELS } from "@/features/inbox/conversation-view";
import { type LiveState } from "@/features/inbox/live";
import { useLiveState } from "@/features/inbox/live-provider";
import { SHORTCUTS, useInboxShortcuts } from "@/features/inbox/shortcuts";
import { useTeams } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

export { customerName };

/** The shared inbox: queues on the left, the chosen conversation (`?id=`) in the middle. */
export function InboxPage({ conversationId }: { conversationId: string | null }) {
  return (
    <RequirePermission permission="inbox.handle" what="the inbox">
      {(organizationId) => (
        <Inbox organizationId={organizationId} conversationId={conversationId} />
      )}
    </RequirePermission>
  );
}

const QUEUES = [
  { id: "mine", label: "Mine", filters: { assignee: "me" }, empty: "Nothing assigned to you" },
  {
    id: "unassigned",
    label: "Unassigned",
    filters: { assignee: "unassigned" },
    empty: "No unassigned conversations",
  },
  { id: "all", label: "All", filters: {}, empty: "No conversations match" },
] as const;

type QueueId = (typeof QUEUES)[number]["id"];

function Inbox({
  organizationId,
  conversationId,
}: {
  organizationId: string;
  conversationId: string | null;
}) {
  const router = useRouter();
  const live = useLiveState();
  const [queue, setQueue] = useState<QueueId>("mine");
  const [status, setStatus] = useState<ConversationStatus | "">("open");
  const [teamId, setTeamId] = useState("");
  const [unread, setUnread] = useState(false);
  const [listHidden, setListHidden] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(true);
  const [helpOpen, setHelpOpen] = useState(false);

  const current = QUEUES.find((item) => item.id === queue) ?? QUEUES[0];
  const filters: InboxFilters = {
    ...current.filters,
    status: status || undefined,
    teamId: teamId || undefined,
    unread,
  };
  const conversations = useConversations(organizationId, filters);
  const items = useMemo(
    () => conversations.data?.pages.flatMap((page) => page.items) ?? [],
    [conversations.data],
  );

  const open = useCallback(
    (id: string | undefined) => {
      if (id) router.push(`/inbox/?id=${id}`);
    },
    [router],
  );

  /** The conversation after (or, at the end, before) the open one: where J and "resolve" go. */
  const neighbour = useCallback(
    (step: 1 | -1) => {
      if (items.length === 0) return undefined;
      const index = items.findIndex((item) => item.id === conversationId);
      if (index === -1) return items[0]?.id;
      return items[index + step]?.id;
    },
    [items, conversationId],
  );

  const onResolved = useCallback(() => {
    // Read the list as it is now, before the resolved row leaves it.
    open(neighbour(1) ?? neighbour(-1));
  }, [open, neighbour]);

  useInboxShortcuts({
    next: () => open(neighbour(1)),
    previous: () => open(neighbour(-1)),
    toggleList: () => setListHidden((hidden) => !hidden),
    help: () => setHelpOpen(true),
  });

  const commands = useMemo<Command[]>(
    () => [
      {
        id: "inbox:shortcuts",
        label: "Inbox keyboard shortcuts",
        section: "Inbox",
        icon: Keyboard,
        keywords: "keys help",
        run: () => setHelpOpen(true),
      },
      ...items.map((item) => ({
        id: `inbox:open:${item.id}`,
        label: `Find conversation: ${customerName(item)}`,
        section: "Conversations",
        icon: MessageCircle,
        keywords: `open ${item.customer?.identifier_value ?? ""} ${item.customer?.profile_name ?? ""}`,
        run: () => open(item.id),
      })),
    ],
    [items, open],
  );
  usePageCommands(commands);

  const activeFilters = (status !== "open" ? 1 : 0) + (teamId ? 1 : 0) + (unread ? 1 : 0);

  return (
    // Full height under the top bar; cancels the page padding of the dashboard layout.
    <div className="bg-canvas -mx-4 -my-6 flex h-[calc(100dvh-3.5rem)] min-h-0 sm:-mx-8 sm:-my-8">
      <section
        aria-label="Conversation list"
        className={cn(
          "border-line bg-surface min-h-0 w-full shrink-0 flex-col border-r md:w-80 lg:w-96",
          conversationId ? "hidden md:flex" : "flex",
          listHidden && "md:hidden",
        )}
      >
        <div className="flex items-center gap-2 px-4 pt-3 pb-1">
          <h1 className="text-base font-semibold">Inbox</h1>
          <LiveDot state={live} />
          <div className="ml-auto flex items-center gap-1">
            <Tooltip content="Keyboard shortcuts ( ? )">
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label="Keyboard shortcuts"
                onClick={() => setHelpOpen(true)}
              >
                <Keyboard aria-hidden="true" />
              </Button>
            </Tooltip>
            <FiltersButton
              count={activeFilters}
              status={status}
              setStatus={setStatus}
              teamId={teamId}
              setTeamId={setTeamId}
              unread={unread}
              setUnread={setUnread}
              organizationId={organizationId}
            />
          </div>
        </div>
        <Tabs
          label="Queue"
          value={queue}
          onValueChange={(next) => setQueue(next as QueueId)}
          items={QUEUES.map((item) => ({ value: item.id, label: item.label }))}
          className="px-2"
        />
        <ConversationList
          query={conversations}
          items={items}
          selectedId={conversationId}
          emptyTitle={current.empty}
        />
      </section>

      <div
        className={cn(
          "min-h-0 min-w-0 flex-1 flex-col",
          conversationId ? "flex" : "hidden md:flex",
        )}
      >
        {conversationId ? (
          <ConversationView
            key={conversationId}
            organizationId={organizationId}
            conversationId={conversationId}
            onResolved={onResolved}
            detailsOpen={detailsOpen}
            onToggleDetails={() => setDetailsOpen((value) => !value)}
          />
        ) : (
          <div className="flex flex-1 items-center justify-center p-6">
            <EmptyState icon={MessagesSquare} title="Choose a conversation" className="border-0">
              Pick one from the list, or press <Kbd>J</Kbd> to open the first.
            </EmptyState>
          </div>
        )}
      </div>

      <ShortcutSheet open={helpOpen} onOpenChange={setHelpOpen} />
    </div>
  );
}

function FiltersButton({
  count,
  status,
  setStatus,
  teamId,
  setTeamId,
  unread,
  setUnread,
  organizationId,
}: {
  count: number;
  status: ConversationStatus | "";
  setStatus: (status: ConversationStatus | "") => void;
  teamId: string;
  setTeamId: (teamId: string) => void;
  unread: boolean;
  setUnread: (unread: boolean) => void;
  organizationId: string;
}) {
  const { can } = useAuth();
  const teams = useTeams(organizationId);
  return (
    <Popover
      title="Filters"
      className="w-64 space-y-3 p-3"
      trigger={
        <Button size="sm" variant="ghost" aria-label={`Filters${count ? `, ${count} on` : ""}`}>
          <SlidersHorizontal aria-hidden="true" />
          {count ? <span className="tabular-nums">{count}</span> : null}
        </Button>
      }
    >
      <SelectField
        label="Status"
        value={status}
        onChange={(event) => setStatus(event.target.value as ConversationStatus | "")}
      >
        <option value="">Any status</option>
        {Object.entries(STATUS_LABELS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </SelectField>
      {can("teams.read") ? (
        <SelectField
          label="Team"
          value={teamId}
          onChange={(event) => setTeamId(event.target.value)}
        >
          <option value="">Any team</option>
          {teams.data
            ?.filter((team) => team.status === "active")
            .map((team) => (
              <option key={team.id} value={team.id}>
                {team.name}
              </option>
            ))}
        </SelectField>
      ) : null}
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={unread}
          onChange={(event) => setUnread(event.target.checked)}
        />
        Unread only
      </label>
    </Popover>
  );
}

const LIVE_TEXT: Record<LiveState, string> = {
  connecting: "Connecting…",
  live: "Live",
  offline: "Reconnecting, refreshing every minute",
  stopped: "Live updates stopped",
};

/** A small dot instead of a text badge; the words are in the tooltip and for screen readers. */
function LiveDot({ state }: { state: LiveState }) {
  return (
    <Tooltip content={LIVE_TEXT[state]}>
      <span
        role="status"
        tabIndex={0}
        className="flex size-5 items-center justify-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-[var(--cc-ring)]"
      >
        <span
          aria-hidden="true"
          className={cn(
            "size-2 rounded-full",
            state === "live" && "bg-success-fg",
            (state === "connecting" || state === "offline") && "bg-warning-fg animate-pulse",
            state === "stopped" && "bg-fg-subtle",
          )}
        />
        <span className="sr-only">{LIVE_TEXT[state]}</span>
      </span>
    </Tooltip>
  );
}

function ShortcutSheet({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Keyboard shortcuts"
      description="They work when you are not typing in a field."
    >
      <dl className="divide-line-subtle divide-y text-sm">
        {SHORTCUTS.map((shortcut) => (
          <div key={shortcut.action} className="flex items-center justify-between py-2">
            <dt>{shortcut.label}</dt>
            <dd className="flex gap-1">
              {shortcut.keys.map((key) => (
                <Kbd key={key}>{key}</Kbd>
              ))}
            </dd>
          </div>
        ))}
        <div className="flex items-center justify-between py-2">
          <dt>Search and run commands</dt>
          <dd className="flex gap-1">
            <Kbd>⌘</Kbd>
            <Kbd>K</Kbd>
          </dd>
        </div>
      </dl>
    </Dialog>
  );
}
