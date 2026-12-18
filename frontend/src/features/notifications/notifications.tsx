"use client";

/** The bell in the top bar, and the notifications page with the person's own preferences. */
import { Bell, BellOff, CheckCheck } from "lucide-react";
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

export function NotificationBell() {
  const { organizationId } = useAuth();
  const unread = useUnreadCount(organizationId);
  const [open, setOpen] = useState(false);
  if (!organizationId) return null;
  const count = unread.data?.unread ?? 0;
  return (
    <Popover
      open={open}
      onOpenChange={setOpen}
      title="Notifications"
      className="w-[min(24rem,calc(100vw-1rem))] p-0"
      trigger={
        <button
          type="button"
          className={buttonClasses({ variant: "ghost", size: "icon", className: "relative" })}
          aria-label={count ? `Notifications, ${count} unread` : "Notifications"}
        >
          <Bell aria-hidden="true" />
          {count ? (
            <span className="absolute top-1 right-1">
              <CountBadge count={count} />
            </span>
          ) : null}
        </button>
      }
    >
      {open ? (
        <BellPanel organizationId={organizationId} unread={count} close={() => setOpen(false)} />
      ) : null}
    </Popover>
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
  const list = useNotifications(organizationId, false);
  const { markRead, markAllRead } = useNotificationMutations(organizationId);
  const items = (list.data?.pages[0]?.items ?? []).slice(0, BELL_ITEMS);
  return (
    <div>
      <div className="border-line-subtle flex items-center justify-between border-b px-4 py-3">
        <p className="text-sm font-semibold">Notifications</p>
        <Button
          variant="ghost"
          size="sm"
          disabled={unread === 0}
          onClick={() => markAllRead.mutate()}
        >
          <CheckCheck aria-hidden="true" />
          Mark all read
        </Button>
      </div>
      <div className="max-h-96 overflow-y-auto p-1">
        {list.isPending ? (
          <SkeletonRows rows={3} className="p-3" />
        ) : list.isError ? (
          <div className="p-3">
            {list.isError ? <QueryError query={list} what="notifications" /> : null}
          </div>
        ) : items.length === 0 ? (
          <p className="text-fg-muted px-3 py-8 text-center text-sm">You are all caught up.</p>
        ) : (
          <ul>
            {items.map((item) => (
              <BellItem
                key={item.id}
                item={item}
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

function BellItem({ item, onOpen }: { item: Notification; onOpen: () => void }) {
  const unread = isUnread(item);
  const content = (
    <>
      <span
        aria-hidden="true"
        className={cn("mt-1.5 size-2 shrink-0 rounded-full", unread ? "bg-info" : "bg-transparent")}
      />
      <span className="min-w-0 flex-1">
        <span
          className={cn(
            "block truncate text-sm",
            unread ? "text-fg font-medium" : "text-fg-secondary",
          )}
        >
          {item.title}
        </span>
        {item.body ? (
          <span className="text-fg-muted block truncate text-xs">{item.body}</span>
        ) : null}
        <span className="text-fg-subtle mt-0.5 block text-xs">{relativeTime(item.created_at)}</span>
      </span>
      {unread ? <span className="sr-only">(unread)</span> : null}
    </>
  );
  const classes = "flex w-full gap-2.5 rounded-md px-3 py-2 text-left hover:bg-muted";
  return (
    <li>
      {item.link ? (
        <Link href={item.link} className={classes} onClick={onOpen}>
          {content}
        </Link>
      ) : (
        <button type="button" className={classes} onClick={onOpen}>
          {content}
        </button>
      )}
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
