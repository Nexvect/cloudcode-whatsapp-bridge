"use client";

/** The bell in the top bar, and the notifications page with the person's own preferences. */
import {
  Bell,
  BellOff,
  CheckCheck,
  ChevronRight,
  CirclePause,
  Unplug,
  UserPlus,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { CountBadge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { cn } from "@/components/ui/cn";
import { EmptyState } from "@/components/ui/empty-state";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { Popover } from "@/components/ui/popover";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import {
  KIND_LABELS,
  useNotificationMutations,
  useNotifications,
  usePreferences,
  useSavePreferences,
  useUnreadCount,
  type Notification,
  type NotificationKind,
} from "@/features/notifications/api";
import { dayKey, dayLabel } from "@/features/inbox/timeline";
import { useAuth } from "@/lib/auth/auth-provider";

const BELL_ITEMS = 8;

function isUnread(item: Notification): boolean {
  return item.read_at === null || item.read_at === undefined;
}

/** "5 min ago", "Yesterday", "12 Dec": short, for lists. */
export function relativeTime(iso: string, now: Date = new Date()): string {
  const then = new Date(iso);
  const seconds = Math.round((now.getTime() - then.getTime()) / 1000);
  if (seconds < 60) return "Just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  if (hours < 48) return "Yesterday";
  return then.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** What the bell shows for each kind, so a glance tells them apart. */
const KIND_ICONS: Record<NotificationKind, LucideIcon> = {
  "conversation.assigned": UserPlus,
  "automation.notify": Workflow,
  "bulk.run_auto_paused": CirclePause,
  "connection.needs_attention": Unplug,
};

/** Rows this new get the arrival animation when they appear in the open panel. */
const FRESH_MS = 60_000;

export function NotificationBell() {
  const { organizationId } = useAuth();
  const unread = useUnreadCount(organizationId);
  const [open, setOpen] = useState(false);
  const count = unread.data?.unread;

  // When the count goes up, ring the bell once. `seen` is the count we last showed; it starts
  // unknown, so the first load (or a reload) never rings. Updating state while rendering is
  // React's way of reacting to a changed value without an effect.
  const [seen, setSeen] = useState<number | undefined>(undefined);
  const [rings, setRings] = useState(0);
  if (count !== undefined && count !== seen) {
    if (seen !== undefined && count > seen) setRings((n) => n + 1);
    setSeen(count);
  }

  if (!organizationId) return null;
  const shown = count ?? 0;
  return (
    <>
      <Popover
        open={open}
        onOpenChange={setOpen}
        title="Notifications"
        className="w-[min(24rem,calc(100vw-1rem))] p-0"
        trigger={
          <button
            type="button"
            className={buttonClasses({ variant: "ghost", size: "icon", className: "relative" })}
            aria-label={shown ? `Notifications, ${shown} unread` : "Notifications"}
          >
            <Bell
              key={rings}
              aria-hidden="true"
              className={cn(
                "origin-top",
                rings > 0 && "motion-safe:animate-[bell-ring_700ms_ease-in-out]",
              )}
            />
            {shown ? (
              // Sits on the button's corner, clear of the bell, with a ring in the page colour so
              // it reads as a separate mark rather than a blob over the icon.
              <span className="pointer-events-none absolute -top-1 left-[1.375rem]">
                <CountBadge
                  key={shown}
                  count={shown}
                  className="ring-canvas ring-2 motion-safe:animate-[badge-pop_250ms_var(--ease-enter)]"
                />
              </span>
            ) : null}
          </button>
        }
      >
        {open ? (
          <BellPanel organizationId={organizationId} unread={shown} close={() => setOpen(false)} />
        ) : null}
      </Popover>
      {/* Read out by screen readers when a new notification arrives. */}
      <span role="status" className="sr-only">
        {rings > 0 && shown ? `${shown} unread notifications` : ""}
      </span>
    </>
  );
}

function BellPanel({
  organizationId,
  unread,
  close,
}: {
  organizationId: string;
  unread: number;
  close: () => void;
}) {
  const [unreadOnly, setUnreadOnly] = useState(false);
  // Rows from just before the panel opened, or that arrive while it is open, animate in.
  const [freshSince] = useState(() => Date.now() - FRESH_MS);
  const list = useNotifications(organizationId, unreadOnly);
  const { markRead, markAllRead } = useNotificationMutations(organizationId);
  const items = (list.data?.pages[0]?.items ?? []).slice(0, BELL_ITEMS);
  return (
    <div>
      <div className="border-line-subtle flex items-center gap-2 border-b px-4 py-3">
        <p className="text-fg text-sm font-semibold">Notifications</p>
        {unread ? (
          <span className="text-fg-muted text-sm tabular-nums">{unread} unread</span>
        ) : null}
        <Button
          variant="ghost"
          size="sm"
          className="ml-auto"
          disabled={unread === 0}
          onClick={() => markAllRead.mutate()}
        >
          <CheckCheck aria-hidden="true" />
          Mark all read
        </Button>
      </div>
      <div className="flex gap-1 px-3 pt-2" role="group" aria-label="Show">
        {[
          { label: "All", value: false },
          { label: "Unread", value: true },
        ].map((option) => (
          <button
            key={option.label}
            type="button"
            aria-pressed={unreadOnly === option.value}
            onClick={() => setUnreadOnly(option.value)}
            className={cn(
              "h-7 rounded-md px-2.5 text-xs font-medium transition-colors",
              unreadOnly === option.value
                ? "bg-muted text-fg"
                : "text-fg-muted hover:text-fg hover:bg-subtle",
            )}
          >
            {option.label}
          </button>
        ))}
      </div>
      <div className="max-h-[26rem] overflow-y-auto p-1.5">
        {list.isPending ? (
          <SkeletonRows rows={3} className="p-3" />
        ) : list.isError ? (
          <div className="p-3">
            <QueryError query={list} what="notifications" />
          </div>
        ) : items.length === 0 ? (
          <p className="text-fg-muted px-3 py-10 text-center text-sm">
            {unreadOnly ? "Nothing unread." : "You are all caught up."}
          </p>
        ) : (
          <ul className="space-y-0.5">
            {items.map((item) => (
              <BellItem
                key={item.id}
                item={item}
                fresh={new Date(item.created_at).getTime() > freshSince}
                onOpen={() => {
                  if (isUnread(item)) markRead.mutate(item.id);
                  close();
                }}
              />
            ))}
          </ul>
        )}
      </div>
      <div className="border-line-subtle border-t p-1">
        <Link
          href="/notifications/"
          onClick={close}
          className="text-ui text-fg-secondary hover:bg-muted hover:text-fg flex h-9 items-center justify-center rounded-md font-medium"
        >
          View all notifications
        </Link>
      </div>
    </div>
  );
}

function BellItem({
  item,
  fresh,
  onOpen,
}: {
  item: Notification;
  fresh: boolean;
  onOpen: () => void;
}) {
  const unread = isUnread(item);
  const Icon = KIND_ICONS[item.kind] ?? Bell;
  return (
    <li className={cn(fresh && "motion-safe:animate-[notice-in_300ms_var(--ease-enter)]")}>
      {/* Every row opens something: its own page when it has one, otherwise the full list. */}
      <Link
        href={item.link ?? "/notifications/"}
        onClick={onOpen}
        className="group hover:bg-muted flex w-full items-start gap-3 rounded-md px-3 py-2.5 text-left"
      >
        <Icon
          aria-hidden="true"
          className={cn("mt-0.5 size-4 shrink-0", unread ? "text-fg" : "text-fg-subtle")}
        />
        <span className="min-w-0 flex-1">
          <span
            className={cn(
              "block text-sm leading-snug",
              unread ? "text-fg font-medium" : "text-fg-secondary",
            )}
          >
            {item.title}
          </span>
          {item.body ? (
            <span className="text-fg-muted mt-0.5 line-clamp-2 block text-xs leading-snug">
              {item.body}
            </span>
          ) : null}
          <span className="text-fg-subtle mt-1 block text-xs">{relativeTime(item.created_at)}</span>
        </span>
        <span className="flex shrink-0 flex-col items-end gap-2 self-stretch">
          <span
            aria-hidden="true"
            className={cn("mt-1.5 size-2 rounded-full", unread ? "bg-info" : "bg-transparent")}
          />
          <ChevronRight
            aria-hidden="true"
            className="text-fg-subtle size-4 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
          />
        </span>
        {unread ? <span className="sr-only">(unread)</span> : null}
      </Link>
    </li>
  );
}

export function NotificationsPage() {
  const { organizationId } = useAuth();
  if (!organizationId) {
    return (
      <>
        <PageHeader title="Notifications" />
        <p className="text-fg-muted text-sm">You are not a member of any organization.</p>
      </>
    );
  }
  return (
    <div className="max-w-3xl">
      <PageHeader title="Notifications" description="Updates about your conversations and sends." />
      <NotificationList organizationId={organizationId} />
      <Preferences organizationId={organizationId} />
    </div>
  );
}

function NotificationList({ organizationId }: { organizationId: string }) {
  const [unreadOnly, setUnreadOnly] = useState(false);
  const list = useNotifications(organizationId, unreadOnly);
  const { markRead, markAllRead } = useNotificationMutations(organizationId);
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <section aria-label="My notifications" className="mb-10">
      <div className="mb-3 flex items-center gap-4">
        <Checkbox
          label="Unread only"
          checked={unreadOnly}
          onChange={(event) => setUnreadOnly(event.target.checked)}
        />
        <Button
          variant="secondary"
          size="sm"
          className="ml-auto"
          onClick={() => markAllRead.mutate()}
        >
          <CheckCheck aria-hidden="true" />
          Mark all read
        </Button>
      </div>
      {list.isPending ? (
        <Loading shape="list" rows={5} />
      ) : list.isError ? (
        <QueryError query={list} what="notifications" />
      ) : items.length === 0 ? (
        <EmptyState icon={BellOff} title="Nothing here yet.">
          New assignments and alerts will show up here.
        </EmptyState>
      ) : (
        <div className="space-y-5">
          {groupByDay(items).map((group) => (
            <section key={group.key} aria-labelledby={`day-${group.key}`}>
              <h3
                id={`day-${group.key}`}
                className="text-fg-muted mb-2 text-xs font-semibold tracking-wide uppercase"
              >
                {group.label}
              </h3>
              <ul className="divide-line-subtle border-line bg-surface divide-y overflow-hidden rounded-xl border">
                {group.items.map((item) => (
                  <NotificationRow
                    key={item.id}
                    item={item}
                    onRead={() => markRead.mutate(item.id)}
                  />
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
      {list.hasNextPage ? (
        <Button
          variant="secondary"
          className="mt-3"
          busy={list.isFetchingNextPage}
          onClick={() => void list.fetchNextPage()}
        >
          Load older
        </Button>
      ) : null}
    </section>
  );
}

/** Notifications under day headings ("Today", "Yesterday", a date), newest day first. */
export function groupByDay<T extends { created_at: string }>(items: T[], now = new Date()) {
  const groups: { key: string; label: string; items: T[] }[] = [];
  for (const item of items) {
    const key = dayKey(item.created_at);
    const last = groups[groups.length - 1];
    if (last?.key === key) last.items.push(item);
    else groups.push({ key, label: dayLabel(item.created_at, now), items: [item] });
  }
  return groups;
}

function NotificationRow({ item, onRead }: { item: Notification; onRead: () => void }) {
  const unread = isUnread(item);
  return (
    <li className={cn("flex items-start gap-3 px-4 py-3", unread && "bg-info-subtle/50")}>
      <span
        aria-hidden="true"
        className={cn("mt-2 size-2 shrink-0 rounded-full", unread ? "bg-info" : "bg-transparent")}
      />
      <div className="min-w-0 flex-1">
        <p className={cn("text-sm", unread ? "text-fg font-medium" : "text-fg-secondary")}>
          {item.link ? (
            <Link
              className="hover:underline"
              href={item.link}
              onClick={unread ? onRead : undefined}
            >
              {item.title}
            </Link>
          ) : (
            item.title
          )}
        </p>
        {item.body ? <p className="text-fg-muted text-sm">{item.body}</p> : null}
        <p className="text-fg-subtle mt-0.5 text-xs">
          <time dateTime={item.created_at} title={new Date(item.created_at).toLocaleString()}>
            {relativeTime(item.created_at)}
          </time>
        </p>
      </div>
      {unread ? (
        <Button variant="ghost" size="sm" onClick={onRead}>
          Mark read
        </Button>
      ) : null}
    </li>
  );
}

function Preferences({ organizationId }: { organizationId: string }) {
  const preferences = usePreferences(organizationId);
  const save = useSavePreferences(organizationId);

  return (
    <section aria-label="Notification preferences">
      <h2 className="mb-1 text-base font-semibold">What to tell me about</h2>
      <p className="text-fg-muted mb-3 text-sm">Changes save as soon as you flip a switch.</p>
      {preferences.isPending ? (
        <Loading shape="table" columns={3} rows={5} />
      ) : preferences.isError ? (
        <QueryError query={preferences} what="notification settings" />
      ) : (
        <div className="border-line bg-surface overflow-hidden rounded-xl border">
          <table className="w-full text-left text-sm">
            <thead className="border-line bg-subtle text-fg-muted border-b text-xs">
              <tr>
                <th className="px-4 py-2 font-medium">When</th>
                <th className="w-28 px-4 py-2 font-medium">In the app</th>
                <th className="w-28 px-4 py-2 font-medium">By email</th>
              </tr>
            </thead>
            <tbody className="divide-line-subtle divide-y">
              {preferences.data.map((pref) => (
                <tr key={pref.kind}>
                  <td className="px-4 py-3">{KIND_LABELS[pref.kind]}</td>
                  {(["in_app", "email"] as const).map((channel) => (
                    <td key={channel} className="px-4 py-3">
                      <Switch
                        checked={pref[channel]}
                        aria-label={`${KIND_LABELS[pref.kind]}: ${channel === "in_app" ? "in the app" : "by email"}`}
                        onCheckedChange={(checked) =>
                          save.mutate(
                            preferences.data.map((p) =>
                              p.kind === pref.kind ? { ...p, [channel]: checked } : p,
                            ),
                          )
                        }
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
