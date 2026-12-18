"use client";

import {
  ArrowLeft,
  Bot,
  CheckCircle2,
  ChevronDown,
  Clock,
  ExternalLink,
  NotebookPen,
  PanelRight,
  RotateCcw,
  Search,
  UserCheck,
  UserMinus,
  Users,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { Command } from "@/components/app-shell/command-palette";
import { usePageCommands } from "@/components/app-shell/page-commands";
import { Avatar } from "@/components/ui/avatar";
import { Button, buttonClasses } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Sheet } from "@/components/ui/dialog";
import { QueryError } from "@/components/ui/query-error";
import { Menu, MenuLabel, MenuRadioGroup, MenuRadioItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { toast } from "@/components/ui/toaster";
import { Tooltip } from "@/components/ui/tooltip";
import {
  useConversation,
  useConversationActions,
  useHistory,
  type Conversation,
  type ConversationActions,
  type ConversationStatus,
} from "@/features/inbox/api";
import { Composer, type ComposerHandle } from "@/features/inbox/composer";
import { MessageTimeline } from "@/features/inbox/message-timeline";
import { useInboxShortcuts } from "@/features/inbox/shortcuts";
import { describeEvent, formatTime } from "@/features/inbox/timeline";
import { useTeamMembers, useTeams } from "@/features/settings/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { contactQuery } from "@/features/contacts/api";
import { usePrefetch } from "@/lib/query/prefetch";

export function customerName(conversation: Conversation): string {
  const customer = conversation.customer;
  return customer?.profile_name || customer?.identifier_value || "Unknown customer";
}

export const STATUS_LABELS: Record<ConversationStatus, string> = {
  open: "Open",
  pending: "Pending",
  resolved: "Resolved",
};

/** Above this width the details panel sits beside the conversation; below, it is a sheet. */
const WIDE_QUERY = "(min-width: 80rem)";

export function ConversationView({
  organizationId,
  conversationId,
  onResolved,
  detailsOpen,
  onToggleDetails,
}: {
  organizationId: string;
  conversationId: string;
  /** Called after you resolve this conversation, to move on to the next one. */
  onResolved?: () => void;
  detailsOpen: boolean;
  onToggleDetails: () => void;
}) {
  const { me } = useAuth();
  const myId = me?.user.id ?? "";
  const conversation = useConversation(organizationId, conversationId);
  const actions = useConversationActions(organizationId, conversationId, myId);
  const composer = useRef<ComposerHandle>(null);
  const [assignOpen, setAssignOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);

  // Opening a conversation with unread messages marks it read (shared by the whole team).
  const unread = conversation.data?.unread_count ?? 0;
  const markRead = actions.markRead.mutate;
  const markedFor = useRef<string | null>(null);
  useEffect(() => {
    if (unread > 0 && markedFor.current !== conversationId) {
      markedFor.current = conversationId;
      markRead();
    }
  }, [unread, conversationId, markRead]);

  const data = conversation.data;
  const status = data?.status;
  const setStatus = actions.setStatus.mutate;

  const changeStatus = useCallback(
    (next: ConversationStatus) => {
      if (!status || status === next) return;
      const previous = status;
      setStatus(next);
      if (next === "resolved") {
        toast("Conversation resolved", {
          action: { label: "Undo", onClick: () => setStatus(previous) },
        });
        onResolved?.();
      }
    },
    [status, setStatus, onResolved],
  );

  function toggleDetails() {
    const wide = typeof window.matchMedia === "function" && window.matchMedia(WIDE_QUERY).matches;
    if (wide) onToggleDetails();
    else setSheetOpen((open) => !open);
  }

  useInboxShortcuts({
    reply: () => composer.current?.focus("reply"),
    note: () => composer.current?.focus("note"),
    assign: () => setAssignOpen(true),
    resolve: () => changeStatus("resolved"),
    reopen: () => changeStatus("open"),
    toggleDetails,
  });

  const commands = useMemo<Command[]>(
    () => [
      {
        id: "inbox:reply",
        label: "Reply",
        section: "Conversation",
        icon: NotebookPen,
        keywords: "write message answer",
        run: () => composer.current?.focus("reply"),
      },
      {
        id: "inbox:note",
        label: "Add an internal note",
        section: "Conversation",
        icon: NotebookPen,
        keywords: "comment private",
        run: () => composer.current?.focus("note"),
      },
      status === "resolved"
        ? {
            id: "inbox:reopen",
            label: "Reopen conversation",
            section: "Conversation",
            icon: RotateCcw,
            keywords: "open status",
            run: () => changeStatus("open"),
          }
        : {
            id: "inbox:resolve",
            label: "Resolve conversation",
            section: "Conversation",
            icon: CheckCircle2,
            keywords: "close done status",
            run: () => changeStatus("resolved"),
          },
      {
        id: "inbox:pending",
        label: "Mark conversation pending",
        section: "Conversation",
        icon: Clock,
        keywords: "status waiting",
        run: () => changeStatus("pending"),
      },
      {
        id: "inbox:assign",
        label: "Assign conversation",
        section: "Conversation",
        icon: UserCheck,
        keywords: "assignee owner take",
        run: () => setAssignOpen(true),
      },
    ],
    [status, changeStatus],
  );
  usePageCommands(commands);

  if (conversation.isPending) {
    return (
      <div className="flex-1 p-4">
        <SkeletonRows rows={5} />
      </div>
    );
  }
  if (conversation.isError || !data) {
    return (
      <div className="p-4">
        <QueryError query={conversation} what="this conversation" />
      </div>
    );
  }

  const name = customerName(data);

  return (
    <div className="flex min-h-0 min-w-0 flex-1">
      <section
        aria-label={`Conversation with ${name}`}
        className="flex min-h-0 min-w-0 flex-1 flex-col"
      >
        <ConversationHeader
          organizationId={organizationId}
          conversation={data}
          actions={actions}
          myId={myId}
          onStatus={changeStatus}
          assignOpen={assignOpen}
          setAssignOpen={setAssignOpen}
          detailsOpen={detailsOpen}
          onToggleDetails={toggleDetails}
        />
        <MessageTimeline
          organizationId={organizationId}
          conversationId={conversationId}
          customerName={name}
          actions={actions}
        />
        <Composer
          ref={composer}
          organizationId={organizationId}
          conversation={data}
          actions={actions}
        />
      </section>
      {detailsOpen ? (
        <aside
          aria-label="Details"
          className="border-line bg-surface hidden w-80 shrink-0 overflow-y-auto border-l xl:block"
        >
          <DetailsPanel organizationId={organizationId} conversation={data} />
        </aside>
      ) : null}
      <Sheet open={sheetOpen} onOpenChange={setSheetOpen} title="Details" side="right">
        <div className="overflow-y-auto">
          <DetailsPanel organizationId={organizationId} conversation={data} />
        </div>
      </Sheet>
    </div>
  );
}

/* ── Header: who, status, assignee, team, automations ─────────────────────────────────── */

function ConversationHeader({
  organizationId,
  conversation,
  actions,
  myId,
  onStatus,
  assignOpen,
  setAssignOpen,
  detailsOpen,
  onToggleDetails,
}: {
  organizationId: string;
  conversation: Conversation;
  actions: ConversationActions;
  myId: string;
  onStatus: (status: ConversationStatus) => void;
  assignOpen: boolean;
  setAssignOpen: (open: boolean) => void;
  detailsOpen: boolean;
  onToggleDetails: () => void;
}) {
  const { can, me } = useAuth();
  const isAdmin = can("inbox.supervise");
  const teamMembers = useTeamMembers(organizationId, conversation.team_id ?? "");
  const teams = useTeams(organizationId);
  const managesTeam =
    teamMembers.data?.some((member) => member.user_id === myId && member.role === "manager") ??
    false;
  const canAssignOthers = isAdmin || managesTeam;
  const mine = conversation.assignee_user_id === myId;
  const name = customerName(conversation);
  const paused = conversation.automation_paused_at !== null;

  function assign(userId: string | null, assigneeName: string | null) {
    const previous = {
      userId: conversation.assignee_user_id,
      name: conversation.assignee_name,
    };
    if (previous.userId === userId) return;
    actions.assign.mutate({ userId, name: assigneeName });
    toast(userId ? `Assigned to ${userId === myId ? "you" : assigneeName}` : "Unassigned", {
      action: { label: "Undo", onClick: () => actions.assign.mutate(previous) },
    });
  }

  const activeTeams = teams.data?.filter((team) => team.status === "active") ?? [];

  return (
    <header className="border-line bg-surface flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b px-3 py-2.5 sm:px-4">
      <Link
        href="/inbox/"
        aria-label="Back to conversations"
        className={buttonClasses({ variant: "ghost", size: "icon-sm", className: "md:hidden" })}
      >
        <ArrowLeft aria-hidden="true" />
      </Link>
      <Avatar name={name} />
      <div className="mr-auto min-w-0">
        <h2 className="truncate text-sm font-semibold">{name}</h2>
        {conversation.customer?.profile_name ? (
          <p className="text-fg-muted truncate text-xs tabular-nums">
            {conversation.customer.identifier_value}
          </p>
        ) : null}
      </div>

      <div role="group" aria-label="Status" className="bg-muted inline-flex rounded-lg p-0.5">
        {(["open", "pending", "resolved"] as const).map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={conversation.status === value}
            onClick={() => onStatus(value)}
            className={cn(
              "h-7 rounded-md px-2.5 text-xs font-medium transition-colors",
              conversation.status === value
                ? "bg-surface text-fg shadow-xs"
                : "text-fg-muted hover:text-fg",
            )}
          >
            {STATUS_LABELS[value]}
          </button>
        ))}
      </div>

      {canAssignOthers && conversation.team_id !== null ? (
        <AssigneePicker
          open={assignOpen}
          onOpenChange={setAssignOpen}
          conversation={conversation}
          members={teamMembers.data ?? []}
          myId={myId}
          onAssign={assign}
        />
      ) : null}
      {!canAssignOthers && conversation.assignee_user_id === null ? (
        <Button
          size="sm"
          variant="secondary"
          onClick={() => assign(myId, me?.user.full_name ?? "You")}
        >
          <UserCheck aria-hidden="true" />
          Take it
        </Button>
      ) : null}
      {!canAssignOthers && mine ? (
        <Button size="sm" variant="secondary" onClick={() => assign(null, null)}>
          <UserMinus aria-hidden="true" />
          Give back
        </Button>
      ) : null}

      {canAssignOthers ? (
        <Menu
          trigger={
            <Button size="sm" variant="secondary" aria-label="Move to team">
              <Users aria-hidden="true" />
              <span className="max-w-28 truncate">{conversation.team_name ?? "No team"}</span>
              <ChevronDown aria-hidden="true" className="text-fg-muted" />
            </Button>
          }
        >
          <MenuLabel>Move to team</MenuLabel>
          <MenuRadioGroup
            value={conversation.team_id ?? ""}
            onValueChange={(teamId) => {
              const team = activeTeams.find((item) => item.id === teamId);
              if (team && team.id !== conversation.team_id) {
                actions.moveTeam.mutate({ teamId: team.id, name: team.name });
              }
            }}
          >
            {activeTeams.map((team) => (
              <MenuRadioItem key={team.id} value={team.id}>
                {team.name}
              </MenuRadioItem>
            ))}
          </MenuRadioGroup>
        </Menu>
      ) : null}

      <Tooltip content={paused ? "A person is handling it" : "Automations may answer"}>
        <label className="text-fg-secondary flex items-center gap-1.5 text-xs font-medium">
          <Bot aria-hidden="true" className="text-fg-muted size-4" />
          <Switch
            aria-label="Automations"
            checked={!paused}
            onCheckedChange={(on) =>
              on ? actions.resumeAutomation.mutate() : actions.takeOver.mutate()
            }
          />
        </label>
      </Tooltip>

      <Tooltip content="Details ( ] )">
        <Button
          size="icon-sm"
          variant="ghost"
          aria-label={detailsOpen ? "Hide details" : "Show details"}
          aria-pressed={detailsOpen}
          onClick={onToggleDetails}
        >
          <PanelRight aria-hidden="true" />
        </Button>
      </Tooltip>
    </header>
  );
}

function AssigneePicker({
  open,
  onOpenChange,
  conversation,
  members,
  myId,
  onAssign,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  conversation: Conversation;
  members: { user_id: string; full_name: string }[];
  myId: string;
  onAssign: (userId: string | null, name: string | null) => void;
}) {
  const [query, setQuery] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);
  const words = query.trim().toLowerCase();
  const matches = members.filter((member) => member.full_name.toLowerCase().includes(words));
  const me = members.find((member) => member.user_id === myId);

  function pick(userId: string | null, name: string | null) {
    onAssign(userId, name);
    onOpenChange(false);
    setQuery("");
  }

  const option =
    "text-fg-secondary hover:bg-muted hover:text-fg flex h-8 w-full items-center gap-2 rounded-md px-2 text-left text-sm";

  return (
    <Popover
      open={open}
      onOpenChange={onOpenChange}
      title="Assign conversation"
      className="w-64 p-1.5"
      trigger={
        <Button
          size="sm"
          variant="secondary"
          aria-label={`Assignee: ${conversation.assignee_name ?? "nobody"}`}
        >
          {conversation.assignee_name ? (
            <Avatar name={conversation.assignee_name} size="sm" />
          ) : (
            <UserCheck aria-hidden="true" />
          )}
          <span className="max-w-28 truncate">{conversation.assignee_name ?? "Unassigned"}</span>
          <ChevronDown aria-hidden="true" className="text-fg-muted" />
        </Button>
      }
    >
      <div className="border-line-subtle mb-1 flex items-center gap-2 border-b px-2 pb-1.5">
        <Search aria-hidden="true" className="text-fg-subtle size-4" />
        <input
          ref={searchRef}
          autoFocus
          aria-label="Search people"
          placeholder="Search people"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          className="h-8 flex-1 bg-transparent text-sm outline-none"
        />
      </div>
      <div className="max-h-64 overflow-y-auto">
        {me && conversation.assignee_user_id !== myId ? (
          <button type="button" className={option} onClick={() => pick(me.user_id, me.full_name)}>
            <UserCheck aria-hidden="true" className="text-fg-muted size-4" />
            Assign to me
          </button>
        ) : null}
        {matches.map((member) => (
          <button
            key={member.user_id}
            type="button"
            aria-current={member.user_id === conversation.assignee_user_id || undefined}
            className={cn(
              option,
              member.user_id === conversation.assignee_user_id && "bg-muted text-fg",
            )}
            onClick={() => pick(member.user_id, member.full_name)}
          >
            <Avatar name={member.full_name} size="sm" />
            <span className="truncate">{member.full_name}</span>
          </button>
        ))}
        {matches.length === 0 ? (
          <p className="text-fg-muted px-2 py-3 text-center text-sm">
            Nobody in this team matches.
          </p>
        ) : null}
        {conversation.assignee_user_id ? (
          <button type="button" className={option} onClick={() => pick(null, null)}>
            <UserMinus aria-hidden="true" className="text-fg-muted size-4" />
            Unassign
          </button>
        ) : null}
      </div>
    </Popover>
  );
}

/* ── Details panel ───────────────────────────────────────────────────────────────────── */

function DetailsPanel({
  organizationId,
  conversation,
}: {
  organizationId: string;
  conversation: Conversation;
}) {
  const { can } = useAuth();
  const history = useHistory(organizationId, conversation.id);
  const prefetch = usePrefetch();
  const customer = conversation.customer;
  const name = customerName(conversation);
  const rows: [string, string][] = [
    ["Status", STATUS_LABELS[conversation.status]],
    ["Team", conversation.team_name ?? "None (admins only)"],
    ["Assignee", conversation.assignee_name ?? "Unassigned"],
    ["Automations", conversation.automation_paused_at ? "Paused, a person is handling it" : "On"],
    ["Last customer message", formatTime(conversation.last_inbound_at) || "None"],
    [
      "Reply window",
      conversation.window_open
        ? `Open until ${formatTime(conversation.window_expires_at)}`
        : "Closed (templates only)",
    ],
  ];
  return (
    <div className="space-y-6 p-4">
      <div className="flex flex-col items-center gap-2 text-center">
        <Avatar name={name} size="lg" />
        <div>
          <p className="font-semibold">{customer?.profile_name ?? "No WhatsApp name"}</p>
          <p className="text-fg-muted text-sm tabular-nums">{customer?.identifier_value ?? ""}</p>
        </div>
        {can("contacts.read") ? (
          <Link
            className="text-link inline-flex items-center gap-1 text-sm hover:underline"
            href={`/contacts/view/?id=${conversation.contact_id}`}
            {...prefetch(contactQuery(organizationId, conversation.contact_id))}
          >
            Open contact
            <ExternalLink aria-hidden="true" className="size-3.5" />
          </Link>
        ) : null}
      </div>
      <dl className="divide-line-subtle divide-y text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="flex justify-between gap-3 py-2">
            <dt className="text-fg-muted">{label}</dt>
            <dd className="text-right">{value}</dd>
          </div>
        ))}
      </dl>
      <div>
        <h3 className="text-fg-muted mb-2 text-xs font-semibold tracking-wide uppercase">
          History
        </h3>
        {history.isPending ? (
          <SkeletonRows rows={3} />
        ) : history.isError ? (
          <QueryError query={history} what="the history" />
        ) : (history.data?.items.length ?? 0) === 0 ? (
          <p className="text-fg-muted text-sm">Nothing yet.</p>
        ) : (
          <ol className="space-y-2">
            {history.data?.items.map((event) => (
              <li key={event.id} className="text-sm">
                <p>{describeEvent(event)}</p>
                <p className="text-fg-muted text-xs">{formatTime(event.created_at)}</p>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
