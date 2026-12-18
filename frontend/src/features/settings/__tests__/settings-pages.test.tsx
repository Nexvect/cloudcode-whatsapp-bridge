import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmProvider } from "@/components/ui/confirm";
import { OrganizationSettings } from "@/features/settings/organization-settings";
import { TeamsSettings } from "@/features/settings/teams-settings";
import { UsersSettings } from "@/features/settings/users-settings";

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    organizationId: "org1",
    can: () => true,
    me: { user: { id: "u-me" } },
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

const json = (status: number, body: unknown) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status });

const ORG = {
  id: "org1",
  name: "Acme",
  slug: "acme",
  timezone: "Asia/Karachi",
  updated_at: "2026-12-18T10:00:00Z",
};

function stubFetch(routes: (url: string, init?: RequestInit) => Response | undefined) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) =>
    Promise.resolve(routes(url, init) ?? json(200, [])),
  );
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

afterEach(() => vi.unstubAllGlobals());

describe("organization settings", () => {
  it("shows a save bar only after a change, and Discard puts the old value back", async () => {
    stubFetch((url) => (url.endsWith("/organizations/org1") ? json(200, ORG) : undefined));
    wrap(<OrganizationSettings />);

    const name = await screen.findByLabelText("Name");
    expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull();

    fireEvent.input(name, { target: { value: "Acme Ltd" } });
    const bar = screen.getByRole("region", { name: "Unsaved changes" });
    fireEvent.click(within(bar).getByRole("button", { name: "Discard" }));
    expect(name).toHaveValue("Acme");
    expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull();
  });

  it("saves from the bar and sends only name and time zone", async () => {
    let patched: unknown;
    let stored = ORG;
    stubFetch((url, init) => {
      if (url.endsWith("/organizations/org1") && init?.method === "PATCH") {
        patched = JSON.parse(String(init.body));
        stored = { ...ORG, name: "Acme Ltd", updated_at: "2026-12-18T11:00:00Z" };
        return json(200, stored);
      }
      if (url.endsWith("/organizations/org1")) return json(200, stored);
      return undefined;
    });
    wrap(<OrganizationSettings />);

    fireEvent.input(await screen.findByLabelText("Name"), { target: { value: "Acme Ltd" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(patched).toEqual({ name: "Acme Ltd", timezone: "Asia/Karachi" }));
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull(),
    );
    expect(screen.getByLabelText("Name")).toHaveValue("Acme Ltd");
  });
});

describe("users settings", () => {
  const members = {
    items: [
      {
        membership_id: "m1",
        user_id: "u-me",
        full_name: "Basil",
        email: "basil@example.com",
        role: "admin",
        status: "active",
        mfa_enabled: true,
      },
      {
        membership_id: "m2",
        user_id: "u2",
        full_name: "Sara",
        email: "sara@example.com",
        role: "agent",
        status: "invited",
        mfa_enabled: false,
      },
    ],
    next_cursor: null,
  };

  it("lists people in a table and invites from a dialog", async () => {
    let invited: unknown;
    stubFetch((url, init) => {
      if (url.endsWith("/users") && init?.method === "POST") {
        invited = JSON.parse(String(init.body));
        return json(201, { ...members.items[1], membership_id: "m3" });
      }
      if (url.includes("/users?")) return json(200, members);
      return undefined;
    });
    wrap(<UsersSettings />);

    const sara = (await screen.findByText("Sara")).closest("tr")!;
    expect(within(sara).getByText("invited")).toBeVisible();
    // No menu on your own row, so you cannot remove yourself.
    expect(screen.queryByRole("button", { name: "More for Basil" })).toBeNull();
    expect(screen.getByRole("button", { name: "More for Sara" })).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Invite user" }));
    const form = await screen.findByRole("form", { name: "Invite a user" });
    fireEvent.change(within(form).getByLabelText("Email"), {
      target: { value: "omar@example.com" },
    });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Omar" } });
    fireEvent.submit(form);
    expect(await screen.findByText("Invitation sent to omar@example.com.")).toBeVisible();
    expect(invited).toEqual({ email: "omar@example.com", full_name: "Omar", role: "agent" });
  });
});

describe("teams settings", () => {
  it("renames a team in a dialog, not a browser prompt", async () => {
    const prompt = vi.spyOn(window, "prompt");
    let renamed: unknown;
    stubFetch((url, init) => {
      if (url.endsWith("/teams/t1") && init?.method === "PATCH") {
        renamed = JSON.parse(String(init.body));
        return json(200, { id: "t1", name: "Support", is_default: true, status: "active" });
      }
      if (url.endsWith("/teams"))
        return json(200, [{ id: "t1", name: "Sales", is_default: true, status: "active" }]);
      return undefined;
    });
    wrap(<TeamsSettings />);

    fireEvent.click(await screen.findByRole("button", { name: "More for Sales" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Rename" }));
    const form = await screen.findByRole("form", { name: "Rename team" });
    fireEvent.change(within(form).getByLabelText("New team name"), {
      target: { value: "Support" },
    });
    fireEvent.submit(form);
    await waitFor(() => expect(renamed).toEqual({ name: "Support" }));
    expect(prompt).not.toHaveBeenCalled();
  });

  it("shows an empty state with a way to create the first team", async () => {
    stubFetch(() => undefined);
    wrap(<TeamsSettings />);
    expect(await screen.findByText("No teams yet.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Create a team" })).toBeVisible();
  });
});
