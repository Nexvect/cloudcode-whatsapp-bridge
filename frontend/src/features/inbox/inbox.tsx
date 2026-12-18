"use client";

import Link from "next/link";
import { useState } from "react";

import { FormError, SelectField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import {
  useConversations,
  type Conversation,
  type ConversationStatus,
  type InboxFilters,
} from "@/features/inbox/api";
import { ConversationView } from "@/features/inbox/conversation-view";
import { useInboxLive, type LiveState } from "@/features/inbox/live";
import { formatTime } from "@/features/inbox/timeline";
import { useTeams } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

/** The shared inbox: queues on the left, the chosen conversation (`?id=`) on the right. */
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
  { id: "mine", label: "Mine", filters: { assignee: "me" } },
  { id: "unassigned", label: "Unassigned", filters: { assignee: "unassigned" } },
  { id: "all", label: "All I can see", filters: {} },
] as const;

const STATUS_LABELS: Record<ConversationStatus, string> = {
  open: "Open",
  pending: "Pending",
  resolved: "Resolved",
};

function Inbox({
  organizationId,
  conversationId,
}: {
  organizationId: string;
  conversationId: string | null;
}) {
  const { can } = useAuth();
  const live = useInboxLive(organizationId);
  const [queue, setQueue] = useState<(typeof QUEUES)[number]["id"]>("mine");
  const [status, setStatus] = useState<ConversationStatus | "">("open");
  const [teamId, setTeamId] = useState("");
  const [unread, setUnread] = useState(false);
  const teams = useTeams(organizationId);

  const filters: InboxFilters = {
    ...QUEUES.find((item) => item.id === queue)?.filters,
    status: status || undefined,
    teamId: teamId || undefined,
    unread,
  };
  const conversations = useConversations(organizationId, filters);

  return (
    <div className="space-y-4">
      <PageHeader title="Inbox">
        <LiveBadge state={live} />
      </PageHeader>

      <div className="flex flex-wrap items-end gap-3">
        <div role="tablist" aria-label="Queue" className="flex gap-1">
          {QUEUES.map((item) => (
            <button
              key={item.id}
              role="tab"
              type="button"
              aria-selected={queue === item.id}
              onClick={() => setQueue(item.id)}
              className={`rounded px-3 py-2 text-sm ${
                queue === item.id
                  ? "bg-accent text-on-accent"
                  : "border-line-strong bg-surface border"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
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
        {can("teams.read") && (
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
        )}
        <label className="flex items-center gap-2 pb-2 text-sm">
          <input
            type="checkbox"
            checked={unread}
            onChange={(event) => setUnread(event.target.checked)}
          />
          Unread only
        </label>
      </div>

      <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
        <section aria-label="Conversations" className="space-y-1">
          {conversations.isPending ? (
            <Loading />
          ) : conversations.isError ? (
            <FormError error={conversations.error} />
          ) : conversations.data.items.length === 0 ? (
            <p className="border-line-strong text-fg-muted rounded border border-dashed p-6 text-sm">
              Nothing here right now.
            </p>
          ) : (
            <ul className="divide-line-subtle border-line bg-surface divide-y rounded border">
              {conversations.data.items.map((conversation) => (
                <ConversationRow
                  key={conversation.id}
                  conversation={conversation}
                  selected={conversation.id === conversationId}
                />
              ))}
            </ul>
          )}
        </section>

        <section aria-label="Conversation">
          {conversationId ? (
            <ConversationView
              key={conversationId}
              organizationId={organizationId}
              conversationId={conversationId}
            />
          ) : (
            <p className="border-line-strong text-fg-muted rounded border border-dashed p-10 text-center text-sm">
              Choose a conversation.
            </p>
          )}
        </section>
      </div>
    </div>
  );
}

export function customerName(conversation: Conversation): string {
  const customer = conversation.customer;
  return customer?.profile_name || customer?.identifier_value || "Unknown customer";
}

function ConversationRow({
  conversation,
  selected,
}: {
  conversation: Conversation;
  selected: boolean;
}) {
  return (
    <li>
      <Link
        href={`/inbox/?id=${conversation.id}`}
        aria-current={selected ? "page" : undefined}
        className={`hover:bg-subtle block px-3 py-2 ${selected ? "bg-muted" : ""}`}
      >
        <div className="flex items-center justify-between gap-2">
          <span className={`truncate ${conversation.unread_count > 0 ? "font-semibold" : ""}`}>
            {customerName(conversation)}
          </span>
          <span className="text-fg-muted shrink-0 text-xs">
            {formatTime(conversation.last_message_at)}
          </span>
        </div>
        <div className="text-fg-muted flex items-center justify-between gap-2 text-sm">
          <span className="truncate">{conversation.last_message_preview ?? ""}</span>
          {conversation.unread_count > 0 && (
            <span
              aria-label={`${conversation.unread_count} unread`}
              className="bg-whatsapp text-on-whatsapp shrink-0 rounded-full px-2 text-xs font-medium"
            >
              {conversation.unread_count}
            </span>
          )}
        </div>
        <div className="text-fg-muted text-xs">
          {[
            conversation.team_name ?? "No team",
            conversation.assignee_name ?? "Unassigned",
            STATUS_LABELS[conversation.status],
          ].join(" · ")}
        </div>
      </Link>
    </li>
  );
}

function LiveBadge({ state }: { state: LiveState }) {
  const text = {
    connecting: "Connecting…",
    live: "Live",
    offline: "Reconnecting, refreshing every minute",
    stopped: "Live updates stopped",
  }[state];
  return (
    <span
      role="status"
      className={`rounded px-2 py-1 text-xs ${
        state === "live" ? "bg-success-subtle text-success-fg" : "bg-muted text-fg-secondary"
      }`}
    >
      {text}
    </span>
  );
}
