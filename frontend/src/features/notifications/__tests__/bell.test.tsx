import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NotificationBell } from "@/features/notifications/notifications";
import { notificationKeys } from "@/features/notifications/api";

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({ organizationId: "org1" }),
}));

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

const notification = (id: string, overrides: Record<string, unknown> = {}) => ({
  id,
  kind: "conversation.assigned",
  title: `Notification ${id}`,
  body: "Ali Khan: Where is my order?",
  link: `/inbox/?id=${id}`,
  read_at: null,
  created_at: new Date().toISOString(),
  ...overrides,
});

function setup(unread: number) {
  const state = { unread };
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url.includes("/unread-count")) return Promise.resolve(json({ unread: state.unread }));
      if (url.includes("unread=true")) {
        return Promise.resolve(json({ items: [notification("a")], next_cursor: null }));
      }
      return Promise.resolve(
        json({
          items: [
            notification("a"),
            notification("b", { read_at: "2026-12-18T09:00:00Z", link: null }),
          ],
          next_cursor: null,
        }),
      );
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <NotificationBell />
    </QueryClientProvider>,
  );
  return { client, state };
}

afterEach(() => vi.unstubAllGlobals());

describe("NotificationBell", () => {
  it("shows the unread count next to the bell, not over it", async () => {
    setup(3);
    const bell = await screen.findByRole("button", { name: "Notifications, 3 unread" });
    expect(within(bell).getByText("3").closest("span.absolute")?.className).toContain("left-");
  });

  it("opens a panel where every row links somewhere", async () => {
    setup(1);
    fireEvent.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    const first = await screen.findByRole("link", { name: /Notification a/ });
    expect(first.getAttribute("href")).toMatch(/^\/inbox\/?\?id=a$/);
    // A notification without its own page opens the full list.
    const second = screen.getByRole("link", { name: /Notification b/ });
    expect(second.getAttribute("href")).toMatch(/^\/notifications\/?$/);
  });

  it("filters to unread", async () => {
    setup(1);
    fireEvent.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    await screen.findByRole("link", { name: /Notification b/ });
    fireEvent.click(screen.getByRole("button", { name: "Unread" }));
    await screen.findByText("Notification a");
    expect(screen.queryByText("Notification b")).toBeNull();
  });

  it("rings the bell when a new notification arrives, but not on the first load", async () => {
    const { client, state } = setup(1);
    const bell = await screen.findByRole("button", { name: "Notifications, 1 unread" });
    expect(bell.querySelector("svg")?.getAttribute("class")).not.toContain("bell-ring");
    state.unread = 2;
    await act(() => client.invalidateQueries({ queryKey: notificationKeys.all("org1") }));
    const rung = await screen.findByRole("button", { name: "Notifications, 2 unread" });
    expect(rung.querySelector("svg")?.getAttribute("class")).toContain("bell-ring");
  });
});
