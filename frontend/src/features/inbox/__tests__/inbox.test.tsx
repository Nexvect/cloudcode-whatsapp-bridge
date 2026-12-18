import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Conversation } from "@/features/inbox/api";
import { InboxPage } from "@/features/inbox/inbox";

const auth = vi.hoisted(() => ({ permissions: ["inbox.handle", "teams.read", "contacts.read"] }));
const push = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    organizationId: "org1",
    me: { user: { id: "me", full_name: "Me" } },
    can: (permission: string) => auth.permissions.includes(permission),
  }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const conversation = (overrides: Partial<Conversation> = {}): Conversation =>
  ({
    id: "c1",
    phone_number_id: "p1",
    contact_id: "k1",
    customer: {
      identity_id: "i1",
      contact_id: "k1",
      identifier_type: "phone",
      identifier_value: "+923001234567",
      profile_name: "Ali Khan",
    },
    status: "open",
    automation_state: "idle",
    automation_paused_at: null,
    team_id: "t1",
    team_name: "Support",
    assignee_user_id: null,
    assignee_name: null,
    assigned_at: null,
    last_inbound_at: "2026-12-17T10:00:00Z",
    last_outbound_at: null,
    last_message_at: "2026-12-17T10:00:00Z",
    last_message_preview: "Where is my order?",
    unread_count: 2,
    window_expires_at: "2026-12-18T10:00:00Z",
    window_open: true,
    ...overrides,
  }) as Conversation;

type Handler = (url: string, init?: RequestInit) => Response | undefined;

function stubApi(current: Conversation, extra: Handler = () => undefined) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    const handled = extra(url, init);
    if (handled) return Promise.resolve(handled);
    if (url.includes("/conversations?")) {
      return Promise.resolve(json(200, { items: [current], next_cursor: null }));
    }
    if (url.endsWith("/conversations/c1") || url.endsWith("/read")) {
      return Promise.resolve(json(200, current));
    }
    if (url.includes("/messages") && (init?.method ?? "GET") === "GET") {
      return Promise.resolve(
        json(200, {
          items: [
            {
              id: "m1",
              conversation_id: "c1",
              direction: "inbound",
              source: "customer",
              message_type: "text",
              content: { body: "Where is my order?" },
              occurred_at: "2026-12-17T10:00:00Z",
              processing_state: null,
              provider_status: null,
            },
          ],
          next_cursor: null,
        }),
      );
    }
    if (url.includes("/notes") || url.includes("/events")) {
      return Promise.resolve(json(200, { items: [], next_cursor: null }));
    }
    if (url.includes("/teams/t1/members")) {
      return Promise.resolve(
        json(200, [{ user_id: "me", full_name: "Me", email: "", role: "member", added_at: "" }]),
      );
    }
    if (url.includes("/teams")) {
      return Promise.resolve(json(200, [{ id: "t1", name: "Support", status: "active" }]));
    }
    if (url.includes("/whatsapp/templates")) {
      return Promise.resolve(
        json(200, [
          {
            id: "tp1",
            name: "order_update",
            language: "en",
            is_sendable: true,
            components: [{ type: "BODY", text: "Hi {{1}}" }],
          },
        ]),
      );
    }
    return Promise.resolve(json(404, { error: { code: "NOT_FOUND", message: "nope" } }));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{children}</QueryClientProvider>);
}

afterEach(() => {
  vi.unstubAllGlobals();
  push.mockReset();
  auth.permissions = ["inbox.handle", "teams.read", "contacts.read"];
});

describe("Inbox", () => {
  it("lists conversations from the chosen queue", async () => {
    const fetchMock = stubApi(conversation());
    wrap(<InboxPage conversationId={null} />);

    expect(await screen.findByRole("link", { name: /Ali Khan/ })).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/inbox\/?\?id=c1$/),
    );
    expect(screen.getByLabelText("2 unread")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("assignee=me"))).toBe(true);

    fireEvent.click(screen.getByRole("tab", { name: "Unassigned" }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([url]) => String(url).includes("assignee=unassigned")),
      ).toBe(true),
    );
  });

  it("opens a conversation, marks it read and lets an agent take it", async () => {
    const fetchMock = stubApi(conversation());
    wrap(<InboxPage conversationId="c1" />);

    expect(await screen.findByText("Where is my order?", { selector: "p" })).toBeInTheDocument();
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([url, init]) => String(url).endsWith("/read") && init?.method === "POST",
        ),
      ).toBe(true),
    );

    fireEvent.click(await screen.findByRole("button", { name: "Take it" }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) => String(url).endsWith("/assignee"));
      expect(call?.[1]?.body).toBe(JSON.stringify({ assignee_user_id: "me" }));
    });
    expect(screen.queryByRole("button", { name: /^Assignee:/ })).not.toBeInTheDocument();
  });

  it("sends a text reply with an idempotency key", async () => {
    const fetchMock = stubApi(conversation(), (url, init) =>
      url.endsWith("/messages") && init?.method === "POST" ? json(201, { id: "m2" }) : undefined,
    );
    wrap(<InboxPage conversationId="c1" />);

    fireEvent.change(await screen.findByLabelText("Reply"), { target: { value: "On its way" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([url, init]) => String(url).endsWith("/messages") && init?.method === "POST",
      );
      expect(call?.[1]?.body).toBe(
        JSON.stringify({ message: { type: "text", text: "On its way" } }),
      );
      expect(new Headers(call?.[1]?.headers).get("Idempotency-Key")).toBeTruthy();
    });
  });

  it("offers only templates once the 24-hour window has closed", async () => {
    const fetchMock = stubApi(conversation({ window_open: false, unread_count: 0 }), (url, init) =>
      url.endsWith("/messages") && init?.method === "POST" ? json(201, { id: "m3" }) : undefined,
    );
    wrap(<InboxPage conversationId="c1" />);

    expect(await screen.findByText(/24-hour window is closed/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Reply")).not.toBeInTheDocument();

    const picker = await screen.findByRole("combobox", { name: "Template" });
    fireEvent.focus(picker);
    fireEvent.change(picker, { target: { value: "order" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /order_update/ }));
    fireEvent.change(screen.getByLabelText("Value for {{1}}"), { target: { value: "Ali" } });
    expect(screen.getByText("Hi Ali")).toBeInTheDocument(); // the preview
    fireEvent.click(screen.getByRole("button", { name: "Send template" }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([url, init]) => String(url).endsWith("/messages") && init?.method === "POST",
      );
      expect(call?.[1]?.body).toBe(
        JSON.stringify({
          message: { type: "template", template_id: "tp1", body_parameters: ["Ali"] },
        }),
      );
    });
  });

  it("lets admins assign anyone in the team", async () => {
    auth.permissions = ["inbox.handle", "inbox.supervise", "teams.read", "contacts.read"];
    stubApi(conversation());
    wrap(<InboxPage conversationId="c1" />);
    expect(await screen.findByRole("button", { name: "Assignee: nobody" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Move to team" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Take it" })).not.toBeInTheDocument();
  });

  it("refuses people without the inbox permission", () => {
    auth.permissions = ["contacts.read"];
    stubApi(conversation());
    wrap(<InboxPage conversationId={null} />);
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
  });
});

/** A response the test releases by hand, to look at the screen before the server answers. */
function deferred() {
  let release: (response: Response) => void = () => {};
  const promise = new Promise<Response>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

describe("Inbox, optimistic (UI revamp Phase 2)", () => {
  it("shows a sent message at once, before the server answers", async () => {
    const answer = deferred();
    stubApi(conversation({ unread_count: 0 }), (url, init) =>
      url.endsWith("/messages") && init?.method === "POST" ? undefined : undefined,
    );
    const base = vi.mocked(fetch);
    const fetchMock = vi.fn((url: string, init?: RequestInit) =>
      url.endsWith("/messages") && init?.method === "POST" ? answer.promise : base(url, init),
    );
    vi.stubGlobal("fetch", fetchMock);
    wrap(<InboxPage conversationId="c1" />);

    const box = await screen.findByLabelText("Reply");
    fireEvent.change(box, { target: { value: "Packed and ready" } });
    fireEvent.keyDown(box, { key: "Enter" });

    // On screen with a clock while the request is still open; the box is already empty.
    expect(await screen.findByText("Packed and ready")).toBeInTheDocument();
    expect(screen.getByText("Sending")).toBeInTheDocument();
    expect(box).toHaveValue("");
    answer.release(json(202, { id: "m9" }));
  });

  it("keeps a failed send with its text, and Retry reuses the idempotency key", async () => {
    let attempts = 0;
    const fetchMock = stubApi(conversation({ unread_count: 0 }), (url, init) => {
      if (!(url.endsWith("/messages") && init?.method === "POST")) return undefined;
      attempts += 1;
      return attempts === 1
        ? json(503, { error: { code: "UNAVAILABLE", message: "Try again" } })
        : json(202, { id: "m9" });
    });
    wrap(<InboxPage conversationId="c1" />);

    fireEvent.change(await screen.findByLabelText("Reply"), { target: { value: "Still there?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText("Not sent.")).toBeInTheDocument();
    expect(screen.getByText("Still there?")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(attempts).toBe(2));
    const keys = fetchMock.mock.calls
      .filter(([url, init]) => String(url).endsWith("/messages") && init?.method === "POST")
      .map(([, init]) => new Headers(init?.headers).get("Idempotency-Key"));
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
    await waitFor(() => expect(screen.queryByText("Not sent.")).not.toBeInTheDocument());
  });

  it("changes the status at once and puts it back when the server refuses", async () => {
    const answer = deferred();
    stubApi(conversation({ unread_count: 0 }), (url, init) =>
      url.endsWith("/status") && init?.method === "PUT" ? undefined : undefined,
    );
    const base = vi.mocked(fetch);
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit) =>
        url.endsWith("/status") && init?.method === "PUT" ? answer.promise : base(url, init),
      ),
    );
    wrap(<InboxPage conversationId="c1" />);

    const pending = await screen.findByRole("button", { name: "Pending" });
    expect(screen.getByRole("button", { name: "Open" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(pending);
    await waitFor(() => expect(pending).toHaveAttribute("aria-pressed", "true"));

    answer.release(json(409, { error: { code: "CONFLICT", message: "Changed" } }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Open" })).toHaveAttribute("aria-pressed", "true"),
    );
  });

  it("clears the unread badge as soon as the conversation opens", async () => {
    const answer = deferred();
    // In "Mine", so the row stays in the list after the change.
    stubApi(conversation({ assignee_user_id: "me", assignee_name: "Me" }));
    const base = vi.mocked(fetch);
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit) =>
        url.endsWith("/read") && init?.method === "POST" ? answer.promise : base(url, init),
      ),
    );
    wrap(<InboxPage conversationId="c1" />);
    // The badge clears while the mark-as-read request is still open.
    expect(await screen.findByRole("link", { name: /Ali Khan/ })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByLabelText("2 unread")).not.toBeInTheDocument());
    expect(screen.getByRole("link", { name: /Ali Khan/ })).toBeInTheDocument();
    answer.release(json(200, conversation({ unread_count: 0 })));
  });

  it("moves to the next conversation with J", async () => {
    stubApi(conversation({ unread_count: 0 }));
    wrap(<InboxPage conversationId={null} />);
    await screen.findByRole("link", { name: /Ali Khan/ });
    fireEvent.keyDown(document.body, { key: "j" });
    expect(push).toHaveBeenCalledWith("/inbox/?id=c1");
  });

  it("ignores shortcuts while typing", async () => {
    stubApi(conversation({ unread_count: 0 }));
    wrap(<InboxPage conversationId="c1" />);
    const box = await screen.findByLabelText("Reply");
    fireEvent.keyDown(box, { key: "j" });
    expect(push).not.toHaveBeenCalled();
  });

  it("opens the shortcut sheet with ?", async () => {
    stubApi(conversation({ unread_count: 0 }));
    wrap(<InboxPage conversationId={null} />);
    await screen.findByRole("link", { name: /Ali Khan/ });
    fireEvent.keyDown(document.body, { key: "?" });
    expect(await screen.findByRole("dialog", { name: "Keyboard shortcuts" })).toBeInTheDocument();
  });
});
