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

describe("ContactList, bulk tag", () => {
  const SALES = { id: "t2", name: "Sales", color: null };

  function stub(onPut: (url: string, body: unknown) => Response) {
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (init?.method === "PUT") return Promise.resolve(onPut(url, JSON.parse(String(init.body))));
      if (url.includes("/contacts?"))
        return Promise.resolve(
          json(200, {
            items: [summary("c1", "Ali Khan"), summary("c2", "Sara Ali"), summary("c3", "Omar")],
            next_cursor: null,
          }),
        );
      if (url.endsWith("/contact-tags"))
        return Promise.resolve(json(200, [{ id: "t1", name: "VIP", color: null }, SALES]));
      return Promise.resolve(json(200, url.includes("/contact-exports") ? { items: [] } : []));
    });
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("adds a tag to the selected contacts at once, keeping their other tags", async () => {
    const puts: Array<[string, unknown]> = [];
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    stub((url, body) => {
      puts.push([url, body]);
      return json(200, {});
    });
    // Hold the first answer back to prove the list changes before the server answers.
    const fetchMock = vi.mocked(fetch);
    const original = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url, init) => {
      if ((init as RequestInit | undefined)?.method === "PUT") await held;
      return original(url, init);
    });
    wrap(<ContactList />);

    fireEvent.click(await screen.findByRole("checkbox", { name: "Select Ali Khan" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Omar" }));
    const header = screen.getByRole("checkbox", { name: "Select all contacts on this page" });
    expect(header).not.toBeChecked();
    expect((header as HTMLInputElement).indeterminate).toBe(true);

    const bar = screen.getByRole("region", { name: "Selected contacts" });
    expect(within(bar).getByText("2 selected")).toBeVisible();
    fireEvent.click(within(bar).getByRole("button", { name: "Add tag" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Sales" }));

    const ali = screen.getByRole("link", { name: "Ali Khan" }).closest("tr")!;
    const sara = screen.getByRole("link", { name: "Sara Ali" }).closest("tr")!;
    expect(await within(ali).findByText("Sales")).toBeVisible();
    expect(within(sara).queryByText("Sales")).toBeNull();
    expect(screen.queryByRole("region", { name: "Selected contacts" })).toBeNull();

    release();
    await waitFor(() => expect(puts).toHaveLength(2));
    expect(puts).toEqual([
      ["/api/v1/organizations/org1/contacts/c1/tags", { tag_ids: ["t1", "t2"] }],
      ["/api/v1/organizations/org1/contacts/c3/tags", { tag_ids: ["t1", "t2"] }],
    ]);
  });

  it("selects the whole page from the header and removes a tag", async () => {
    const puts: unknown[] = [];
    stub((_url, body) => {
      puts.push(body);
      return json(200, {});
    });
    wrap(<ContactList />);

    await screen.findByRole("link", { name: "Ali Khan" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Select all contacts on this page" }));
    expect(screen.getByText("3 selected")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Remove tag" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "VIP" }));
    await waitFor(() => expect(puts).toEqual([{ tag_ids: [] }, { tag_ids: [] }, { tag_ids: [] }]));
  });

  it("shows no checkboxes to people who can only read", async () => {
    auth.permissions = ["contacts.read"];
    stub(() => json(200, {}));
    wrap(<ContactList />);
    await screen.findByRole("link", { name: "Ali Khan" });
    expect(screen.queryByRole("checkbox")).toBeNull();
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
