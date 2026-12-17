import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Conversation } from "@/features/inbox/api";
import { InboxPage } from "@/features/inbox/inbox";

const auth = vi.hoisted(() => ({ permissions: ["inbox.handle", "teams.read", "contacts.read"] }));

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    organizationId: "org1",
    me: { user: { id: "me" } },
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
    if (url.includes("/messages")) {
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
    expect(screen.queryByLabelText("Assign to")).not.toBeInTheDocument();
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

    fireEvent.change(await screen.findByLabelText("Template"), { target: { value: "tp1" } });
    fireEvent.change(screen.getByLabelText("Value for {{1}}"), { target: { value: "Ali" } });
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
    expect(await screen.findByLabelText("Assign to")).toBeInTheDocument();
    expect(screen.getByLabelText("Move to team")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Take it" })).not.toBeInTheDocument();
  });

  it("refuses people without the inbox permission", () => {
    auth.permissions = ["contacts.read"];
    stubApi(conversation());
    wrap(<InboxPage conversationId={null} />);
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
  });
});
