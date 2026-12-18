import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Home, pageCount, setupSteps } from "@/features/home/home";

const auth = vi.hoisted(() => ({
  permissions: ["inbox.handle", "meta_accounts.manage", "users.manage", "bulk.manage"],
  mfa: false,
}));

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    me: {
      user: { full_name: "Basil Test", mfa_enabled: auth.mfa },
      platform_roles: [],
      platform_permissions: [],
      memberships: [],
    },
    membership: { organization_name: "Acme", permissions: auth.permissions },
    organizationId: "org1",
    can: (permission: string) => auth.permissions.includes(permission),
  }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

function stub(routes: Record<string, unknown>) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      for (const [part, body] of Object.entries(routes)) {
        if (String(url).includes(part)) return Promise.resolve(json(200, body));
      }
      return Promise.resolve(json(200, { items: [], next_cursor: null }));
    }),
  );
}

function wrap() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Home />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  auth.mfa = false;
  auth.permissions = ["inbox.handle", "meta_accounts.manage", "users.manage", "bulk.manage"];
});

describe("setupSteps", () => {
  const base = {
    canConnect: true,
    canInvite: true,
    hasWorkingNumber: false,
    memberCount: 1,
    mfaEnabled: false,
  };

  it("lists only the steps this person may take", () => {
    expect(setupSteps(base).map((step) => step.id)).toEqual(["whatsapp", "team", "mfa"]);
    expect(setupSteps({ ...base, canConnect: false, canInvite: false }).map((s) => s.id)).toEqual([
      "mfa",
    ]);
  });

  it("leaves a step out until its facts have loaded", () => {
    expect(
      setupSteps({ ...base, hasWorkingNumber: null, memberCount: null }).map((s) => s.id),
    ).toEqual(["mfa"]);
  });

  it("marks steps done", () => {
    const steps = setupSteps({ ...base, hasWorkingNumber: true, memberCount: 3, mfaEnabled: true });
    expect(steps.every((step) => step.done)).toBe(true);
  });
});

it("pageCount shows a plus when there are more pages", () => {
  expect(pageCount(undefined)).toBeNull();
  expect(pageCount({ items: [1, 2], next_cursor: null })).toBe("2");
  expect(pageCount({ items: [1, 2], next_cursor: "x" })).toBe("2+");
});

describe("Home", () => {
  it("shows the open setup steps, the inbox counts and running sends", async () => {
    stub({
      "/connections": [],
      "/users?": { items: [{ user_id: "u1", full_name: "Basil" }], next_cursor: null },
      "assignee=me": { items: [{ id: "c1" }, { id: "c2" }], next_cursor: "n" },
      "/runs?": {
        items: [
          {
            id: "r1",
            job_id: "j1",
            job_name: "December promo",
            number: 2,
            status: "running",
            eligible_recipients: 1200,
            total_recipients: 1250,
          },
          { id: "r2", job_name: "Old", number: 1, status: "completed", eligible_recipients: 5 },
        ],
        next_cursor: null,
      },
    });
    wrap();

    expect(await screen.findByRole("heading", { name: "Finish setting up" })).toBeInTheDocument();
    expect(await screen.findByText("0 of 3 done")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start: Connect a WhatsApp number" })).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/settings\/whatsapp\/?$/),
    );
    expect(await screen.findByText("2+")).toBeInTheDocument();
    expect(await screen.findByText("December promo")).toBeInTheDocument();
    expect(screen.queryByText("Old")).not.toBeInTheDocument();
  });

  it("hides the checklist once every step is done", async () => {
    auth.mfa = true;
    stub({
      "/connections": [{ id: "w1", state: "active", messaging_accounts: [] }],
      "/users?": {
        items: [
          { user_id: "u1", full_name: "Basil" },
          { user_id: "u2", full_name: "Sara" },
        ],
        next_cursor: null,
      },
    });
    wrap();

    expect(await screen.findByRole("heading", { name: "Your inbox" })).toBeInTheDocument();
    // Wait for both checklist queries to settle before checking it is gone.
    await screen.findAllByText("0");
    expect(screen.queryByRole("heading", { name: "Finish setting up" })).not.toBeInTheDocument();
  });

  it("shows only two-step verification to someone who cannot change the organization", async () => {
    auth.permissions = [];
    stub({});
    wrap();
    expect(await screen.findByText("0 of 1 done")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Your inbox" })).not.toBeInTheDocument();
  });
});
