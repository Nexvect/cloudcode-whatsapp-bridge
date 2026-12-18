"use client";

/** The bell in the top bar, and the notifications page with the person's own preferences. */
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Button, FormError, Notice } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import {
  KIND_LABELS,
  useNotificationMutations,
  useNotifications,
  usePreferences,
  useSavePreferences,
  useUnreadCount,
  type Notification,
  type NotificationPreference,
} from "@/features/notifications/api";
import { useAuth } from "@/lib/auth/auth-provider";

export function NotificationBell() {
  const { organizationId } = useAuth();
  const unread = useUnreadCount(organizationId);
  if (!organizationId) return null;
  const count = unread.data?.unread ?? 0;
  return (
    <Link
      href="/notifications/"
      className="relative text-gray-700 hover:text-gray-900"
      aria-label={count ? `Notifications, ${count} unread` : "Notifications"}
    >
      <span aria-hidden="true">🔔</span>
      {count ? (
        <span className="absolute -top-2 -right-3 rounded-full bg-red-600 px-1.5 text-xs text-white">
          {count > 99 ? "99+" : count}
        </span>
      ) : null}
    </Link>
  );
}

export function NotificationsPage() {
  const { organizationId } = useAuth();
  if (!organizationId) {
    return (
      <>
        <PageHeader title="Notifications" />
        <p className="text-sm text-gray-600">You are not a member of any organization.</p>
      </>
    );
  }
  return (
    <>
      <PageHeader title="Notifications" />
      <NotificationList organizationId={organizationId} />
      <Preferences organizationId={organizationId} />
    </>
  );
}

function NotificationList({ organizationId }: { organizationId: string }) {
  const [unreadOnly, setUnreadOnly] = useState(false);
  const list = useNotifications(organizationId, unreadOnly);
  const { markRead, markAllRead } = useNotificationMutations(organizationId);
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <section aria-label="My notifications" className="mb-10">
      <div className="mb-3 flex items-center gap-4 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={unreadOnly}
            onChange={(event) => setUnreadOnly(event.target.checked)}
          />
          Unread only
        </label>
        <Button
          variant="secondary"
          className="ml-auto"
          busy={markAllRead.isPending}
          onClick={() => markAllRead.mutate()}
        >
          Mark all read
        </Button>
      </div>
      <FormError error={markAllRead.error ?? markRead.error} />
      {list.isPending ? (
        <Loading />
      ) : list.isError ? (
        <FormError error={list.error} />
      ) : items.length === 0 ? (
        <p className="text-sm text-gray-600">Nothing here yet.</p>
      ) : (
        <ul className="divide-y rounded border border-gray-200">
          {items.map((item) => (
            <NotificationRow key={item.id} item={item} onRead={() => markRead.mutate(item.id)} />
          ))}
        </ul>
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

function NotificationRow({ item, onRead }: { item: Notification; onRead: () => void }) {
  const unread = item.read_at === null || item.read_at === undefined;
  return (
    <li className={`flex items-start gap-3 p-3 ${unread ? "bg-blue-50" : ""}`}>
      <div className="flex-1">
        <p className={unread ? "font-medium" : ""}>
          {item.link ? (
            <Link className="underline" href={item.link} onClick={unread ? onRead : undefined}>
              {item.title}
            </Link>
          ) : (
            item.title
          )}
        </p>
        {item.body ? <p className="text-sm text-gray-700">{item.body}</p> : null}
        <p className="text-xs text-gray-500">{new Date(item.created_at).toLocaleString()}</p>
      </div>
      {unread ? (
        <Button variant="secondary" onClick={onRead}>
          Mark read
        </Button>
      ) : null}
    </li>
  );
}

function Preferences({ organizationId }: { organizationId: string }) {
  const preferences = usePreferences(organizationId);
  const save = useSavePreferences(organizationId);
  const [saved, setSaved] = useState(false);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body: NotificationPreference[] = (preferences.data ?? []).map((pref) => ({
      kind: pref.kind,
      in_app: form.get(`${pref.kind}.in_app`) === "on",
      email: form.get(`${pref.kind}.email`) === "on",
    }));
    setSaved(false);
    save.mutate(body, { onSuccess: () => setSaved(true) });
  }

  return (
    <section aria-label="Notification preferences">
      <h2 className="mb-3 text-lg font-semibold">What to tell me about</h2>
      {preferences.isPending ? (
        <Loading />
      ) : preferences.isError ? (
        <FormError error={preferences.error} />
      ) : (
        <form onSubmit={onSubmit} className="max-w-2xl space-y-3">
          <table className="w-full text-left text-sm">
            <thead className="border-b text-gray-500">
              <tr>
                <th className="py-2">When</th>
                <th>In the app</th>
                <th>By email</th>
              </tr>
            </thead>
            <tbody>
              {preferences.data.map((pref) => (
                <tr key={pref.kind} className="border-b">
                  <td className="py-2">{KIND_LABELS[pref.kind]}</td>
                  <td>
                    <input
                      type="checkbox"
                      name={`${pref.kind}.in_app`}
                      defaultChecked={pref.in_app}
                      aria-label={`${KIND_LABELS[pref.kind]}: in the app`}
                    />
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      name={`${pref.kind}.email`}
                      defaultChecked={pref.email}
                      aria-label={`${KIND_LABELS[pref.kind]}: by email`}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Button type="submit" busy={save.isPending}>
            Save preferences
          </Button>
          <FormError error={save.error} />
          {saved ? <Notice>Preferences saved.</Notice> : null}
        </form>
      )}
    </section>
  );
}
