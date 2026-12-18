import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { auditQuery } from "@/features/platform/api";
import { PlatformOperations } from "@/features/platform/operations";
import { SupportAccessSettings } from "@/features/settings/support-access";
import { ConfirmProvider } from "@/components/ui/confirm";

const auth = vi.hoisted(() => ({
  platform: ["platform.operations.read"] as string[],
  permissions: ["audit.read"] as string[],
}));

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    organizationId: "org1",
    me: { platform_permissions: auth.platform },
    can: (permission: string) => auth.permissions.includes(permission),
  }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const overview = {
  platform_sending_paused: false,
  paused_organizations: 0,
  outbox: { pending: 2, dead: 1, oldest_pending_seconds: 95 },
  webhooks: { waiting: 0, oldest_waiting_seconds: null, by_state_last_day: { processed: 4 } },
  bulk_runs_active: {},
  outbound_last_15_minutes: { sent: 3 },
};

const deadEvent = {
  id: "e1",
  event_type: "conversation.assigned",
  aggregate_type: "conversation",
  aggregate_id: "c1",
  organization_id: "org1",
  status: "dead",
  attempts: 8,
  last_error: "boom",
  created_at: "2026-12-18T00:00:00Z",
  published_at: null,
  request_id: null,
};

const organization = {
  id: "org1",
  name: "Acme",
  slug: "acme",
  status: "active",
  sending_paused: false,
  connections_by_state: { active: 1 },
  numbers: 0,
  numbers_paused: 0,
  numbers_low_quality: 0,
};

function stubFetch() {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    if (url.endsWith("/overview")) return Promise.resolve(json(200, overview));
    if (url.includes("/operations/organizations/org1/status") && init?.method === "PUT")
      return Promise.resolve(json(200, { ...organization, status: "suspended" }));
    if (url.includes("/operations/organizations/org1/phone-numbers"))
      return Promise.resolve(json(200, []));
    if (url.includes("/operations/organizations"))
      return Promise.resolve(json(200, { items: [organization], next_cursor: null }));
    if (url.includes("/outbox-events/e1/replay") && init?.method === "POST")
      return Promise.resolve(json(200, { ...deadEvent, status: "pending" }));
    if (url.includes("/outbox-events"))
      return Promise.resolve(json(200, { items: [deadEvent], next_cursor: null }));
    if (url.includes("/support-access/g1/end") && init?.method === "POST")
      return Promise.resolve(json(200, {}));
    if (url.includes("/organizations/org1/support-access"))
      return Promise.resolve(
        json(200, [
          {
            id: "g1",
            organization_id: "org1",
            user_id: "u9",
            reason: "Customer asked us to check a stuck bulk run",
            created_at: "2026-12-18T00:00:00Z",
            expires_at: "2099-01-01T00:00:00Z",
            ended_at: null,
            ended_by_user_id: null,
            active: true,
          },
        ]),
      );
    return Promise.resolve(json(200, { items: [], next_cursor: null }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmProvider>{children}</ConfirmProvider>
    </QueryClientProvider>,
  );
}

const called = (fetchMock: ReturnType<typeof vi.fn>, method: string, path: string) =>
  fetchMock.mock.calls.some(
    ([url, init]) =>
      String(url).includes(path) && (init as RequestInit | undefined)?.method === method,
  );

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  auth.platform = ["platform.operations.read"];
  auth.permissions = ["audit.read"];
});

describe("platform operations page", () => {
  it("is refused without the platform permission", () => {
    auth.platform = [];
    stubFetch();
    wrap(<PlatformOperations />);
    expect(screen.getByText(/the platform console/)).toBeTruthy();
  });

  it("shows health and dead events, but no replay button to read-only staff", async () => {
    stubFetch();
    wrap(<PlatformOperations />);
    expect(await screen.findByText("conversation.assigned")).toBeTruthy();
    expect(screen.getByText(/2 pending \(oldest 1m 35s\)/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Replay" })).toBeNull();
    expect(screen.queryByText("Support access")).toBeNull();
  });

  it("lets operators replay a dead event", async () => {
    auth.platform = ["platform.operations.read", "platform.operations.manage"];
    const fetchMock = stubFetch();
    wrap(<PlatformOperations />);
    fireEvent.click(await screen.findByRole("button", { name: "Replay" }));
    await waitFor(() => expect(called(fetchMock, "POST", "/outbox-events/e1/replay")).toBe(true));
  });

  it("lets operators suspend an organization with a reason", async () => {
    auth.platform = ["platform.operations.read", "platform.operations.manage"];
    const fetchMock = stubFetch();
    wrap(<PlatformOperations />);
    fireEvent.click(await screen.findByRole("button", { name: "Numbers" }));
    const change = await screen.findByRole("button", { name: "Change status" });
    // Never disabled to mean "incomplete": pressing it says what's missing instead.
    expect((change as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(change);
    const summary = await screen.findByRole("alert", { name: "Fix these to continue" });
    expect(summary.textContent).toContain("It's already active. Pick another status.");
    expect(summary.textContent).toContain("Say why, for the audit log.");
    expect(document.activeElement).toBe(summary);
    expect(called(fetchMock, "PUT", "/operations/organizations/org1/status")).toBe(false);
    fireEvent.change(screen.getByLabelText("Organization status"), {
      target: { value: "suspended" },
    });
    fireEvent.change(screen.getByLabelText("Reason (kept in the audit log)"), {
      target: { value: "contract ended" },
    });
    fireEvent.click(change);
    await waitFor(() =>
      expect(called(fetchMock, "PUT", "/operations/organizations/org1/status")).toBe(true),
    );
    const put = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/org1/status"));
    expect(JSON.parse(String((put?.[1] as RequestInit).body))).toEqual({
      status: "suspended",
      reason: "contract ended",
    });
  });

  it("shows no status control to read-only staff", async () => {
    stubFetch();
    wrap(<PlatformOperations />);
    fireEvent.click(await screen.findByRole("button", { name: "Numbers" }));
    expect(await screen.findByText("No numbers.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Change status" })).toBeNull();
  });
});

describe("support access settings", () => {
  it("lists grants and hides the end button without organization.update", async () => {
    stubFetch();
    wrap(<SupportAccessSettings />);
    expect(await screen.findByText(/stuck bulk run/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "End access" })).toBeNull();
  });

  it("lets an admin end a grant", async () => {
    auth.permissions = ["audit.read", "organization.update"];
    const fetchMock = stubFetch();
    wrap(<SupportAccessSettings />);
    fireEvent.click(await screen.findByRole("button", { name: "End access" }));
    // It asks first, and nothing is sent until the admin confirms.
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("End support access now?");
    expect(called(fetchMock, "POST", "/support-access/g1/end")).toBe(false);
    fireEvent.click(within(dialog).getByRole("button", { name: "End access" }));
    await waitFor(() => expect(called(fetchMock, "POST", "/support-access/g1/end")).toBe(true));
  });
});

describe("auditQuery", () => {
  it("drops empty fields and trims the rest", () => {
    const query = new URLSearchParams(
      auditQuery({ action: " support_access.* ", entity_type: "" }),
    );
    expect(query.get("action")).toBe("support_access.*");
    expect(query.has("entity_type")).toBe(false);
    expect(query.get("limit")).toBe("100");
  });
});
