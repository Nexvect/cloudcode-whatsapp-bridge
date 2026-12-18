import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmProvider } from "@/components/ui/confirm";
import type { ContactSummary } from "@/features/contacts/api";
import { ContactList } from "@/features/contacts/contact-list";
import { Group } from "@/features/contacts/duplicates";

const auth = vi.hoisted(() => ({ permissions: ["contacts.read", "contacts.manage"] }));

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    organizationId: "org1",
    can: (permission: string) => auth.permissions.includes(permission),
  }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const summary = (id: string, name: string): ContactSummary => ({
  id,
  display_name: name,
  email: null,
  status: "active",
  source: "manual",
  primary_phone: "+923001234567",
  tags: [{ id: "t1", name: "VIP", color: null }],
  created_at: "2026-12-17T00:00:00Z",
  updated_at: "2026-12-17T00:00:00Z",
});

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmProvider>{children}</ConfirmProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  auth.permissions = ["contacts.read", "contacts.manage"];
});

describe("ContactList", () => {
  it("lists contacts and searches with the filters", async () => {
    const fetchMock = vi.fn((url: string) =>
      Promise.resolve(
        url.includes("/contacts?")
          ? json(200, { items: [summary("c1", "Ali Khan")], next_cursor: null })
          : json(200, url.includes("/contact-exports") ? { items: [] } : []),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ContactList />);

    expect(await screen.findByRole("link", { name: "Ali Khan" })).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/contacts\/view\/?\?id=c1$/),
    );
    expect(screen.getAllByText("VIP").length).toBeGreaterThan(0);

    fireEvent.change(screen.getByLabelText("Search"), { target: { value: " 0300 " } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/organizations/org1/contacts?q=0300&status=active"),
        expect.anything(),
      ),
    );
  });

  it("hides adding and exporting from people who can only read", async () => {
    auth.permissions = ["contacts.read"];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        Promise.resolve(
          json(200, url.includes("/contacts?") ? { items: [], next_cursor: null } : []),
        ),
      ),
    );
    wrap(<ContactList />);
    expect(await screen.findByText("No contacts yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add contact" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Exports" })).not.toBeInTheDocument();
  });
});

describe("ContactList, add and empty states", () => {
  it("adds a contact from a dialog", async () => {
    const fetchMock = vi.fn((url: string, init?: RequestInit) =>
      Promise.resolve(
        init?.method === "POST" && url.endsWith("/contacts")
          ? json(201, { ...summary("c9", "Sara"), phones: [], custom_fields: {} })
          : url.includes("/contacts?")
            ? json(200, { items: [summary("c1", "Ali Khan")], next_cursor: null })
            : json(200, url.includes("/contact-exports") ? { items: [] } : []),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ContactList />);
    await screen.findByRole("link", { name: "Ali Khan" });

    fireEvent.click(screen.getByRole("button", { name: "Add contact" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a contact" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Sara" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add contact" }));
    expect(
      await within(dialog).findByRole("link", { name: "Open the contact" }),
    ).toBeInTheDocument();
  });

  it("offers to clear the search when nothing matches, and retries a failed load", async () => {
    let fail = true;
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) =>
        Promise.resolve(
          url.includes("/contacts?")
            ? fail
              ? json(500, { error: { code: "boom", message: "Server error" } })
              : json(200, { items: [], next_cursor: null })
            : json(200, url.includes("/contact-exports") ? { items: [] } : []),
        ),
      ),
    );
    wrap(<ContactList />);
    expect(await screen.findByText("Could not load contacts.")).toBeInTheDocument();
    fail = false;
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "zz" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("No contacts match.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear search and tag" }));
    expect(await screen.findByText("No contacts yet.")).toBeInTheDocument();
  });
});

describe("duplicate Group", () => {
  const group = {
    reason: "phone" as const,
    value: "+923001234567",
    contacts: [summary("old", "Ali"), summary("new", "Ali K")],
  };

  /** Answer the confirmation dialog that the merge button opens. */
  async function answer(label: "Merge contacts" | "Cancel") {
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: label }));
  }

  it("merges the other contact into the kept one after a confirmation", async () => {
    const onMerge = vi.fn();
    wrap(<Group group={group} canMerge busy={false} onMerge={onMerge} />);
    fireEvent.click(screen.getByRole("button", { name: "Merge Ali K into the kept contact" }));
    expect(await screen.findByText("Merge Ali K into the kept contact?")).toBeInTheDocument();
    expect(onMerge).not.toHaveBeenCalled();
    await answer("Merge contacts");
    await waitFor(() => expect(onMerge).toHaveBeenCalledWith("old", "new"));
  });

  it("lets people keep the newer contact instead", async () => {
    const onMerge = vi.fn();
    wrap(<Group group={group} canMerge busy={false} onMerge={onMerge} />);
    fireEvent.click(screen.getAllByLabelText("Keep")[1]!);
    fireEvent.click(screen.getByRole("button", { name: "Merge Ali into the kept contact" }));
    await answer("Merge contacts");
    await waitFor(() => expect(onMerge).toHaveBeenCalledWith("new", "old"));
  });

  it("does nothing when the confirmation is declined, and shows no buttons to readers", async () => {
    const onMerge = vi.fn();
    const { unmount } = wrap(<Group group={group} canMerge busy={false} onMerge={onMerge} />);
    fireEvent.click(screen.getByRole("button", { name: "Merge Ali K into the kept contact" }));
    await answer("Cancel");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(onMerge).not.toHaveBeenCalled();
    unmount();
    wrap(<Group group={group} canMerge={false} busy={false} onMerge={onMerge} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
