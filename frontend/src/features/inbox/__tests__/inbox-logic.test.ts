import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import {
  inboxKeys,
  insertMessage,
  matchesFilters,
  patchConversationPages,
  type Conversation,
  type ConversationPages,
  type Message,
  type MessagePages,
  type Template,
} from "@/features/inbox/api";
import { filterTemplates, isSubmitKey } from "@/features/inbox/composer";
import { handleHint } from "@/features/inbox/live";
import { isTypingTarget, shortcutFor } from "@/features/inbox/shortcuts";
import {
  dayLabel,
  deliveryTick,
  fillTemplate,
  formatFileSize,
  groupTimeline,
  type TimelineItem,
} from "@/features/inbox/timeline";

const conversation = (overrides: Partial<Conversation> = {}) =>
  ({
    id: "c1",
    status: "open",
    team_id: "t1",
    assignee_user_id: null,
    unread_count: 0,
    ...overrides,
  }) as Conversation;

const message = (overrides: Partial<Message> = {}) =>
  ({
    id: "m1",
    direction: "inbound",
    message_type: "text",
    content: { body: "Hi" },
    occurred_at: "2026-12-17T10:00:00Z",
    processing_state: null,
    provider_status: null,
    failed_at: null,
    ...overrides,
  }) as Message;

const item = (overrides: Partial<Message>): TimelineItem => {
  const m = message(overrides);
  return { kind: "message", at: m.occurred_at, message: m };
};

const template = (text: string) =>
  ({
    id: "t",
    name: "order_update",
    language: "en",
    components: [{ type: "BODY", text }],
  }) as unknown as Template;

describe("matchesFilters", () => {
  it("keeps a row only where it still belongs", () => {
    expect(matchesFilters(conversation({ status: "resolved" }), { status: "open" }, "me")).toBe(
      false,
    );
    expect(matchesFilters(conversation(), { assignee: "unassigned" }, "me")).toBe(true);
    expect(
      matchesFilters(conversation({ assignee_user_id: "me" }), { assignee: "unassigned" }, "me"),
    ).toBe(false);
    expect(matchesFilters(conversation({ assignee_user_id: "me" }), { assignee: "me" }, "me")).toBe(
      true,
    );
    expect(matchesFilters(conversation({ team_id: "t2" }), { teamId: "t1" }, "me")).toBe(false);
    // Opening a row marks it read: it must not vanish from "Unread only" under you.
    expect(matchesFilters(conversation({ unread_count: 0 }), { unread: true }, "me")).toBe(true);
  });
});

describe("patchConversationPages", () => {
  const pages: ConversationPages = {
    pages: [{ items: [conversation(), conversation({ id: "c2" })], next_cursor: null }],
    pageParams: [null],
  };

  it("updates the row in place", () => {
    const next = patchConversationPages(
      pages,
      "c1",
      { unread_count: 0, assignee_name: "Sara" },
      {},
      "me",
    ) as ConversationPages;
    expect(next.pages[0]?.items[0]?.assignee_name).toBe("Sara");
    expect(next.pages[0]?.items).toHaveLength(2);
  });

  it("drops a resolved row from the Open queue", () => {
    const next = patchConversationPages(
      pages,
      "c1",
      { status: "resolved" },
      { status: "open" },
      "me",
    ) as ConversationPages;
    expect(next.pages[0]?.items.map((row) => row.id)).toEqual(["c2"]);
  });

  it("leaves other cache shapes alone", () => {
    expect(patchConversationPages(undefined, "c1", {}, {}, "me")).toBeUndefined();
  });
});

describe("insertMessage", () => {
  const data: MessagePages = {
    pages: [{ items: [message()], next_cursor: null }],
    pageParams: [null],
  };

  it("puts the server's copy first, once", () => {
    const sent = message({ id: "m2", direction: "outbound" });
    const once = insertMessage(data, sent);
    expect(once?.pages[0]?.items.map((m) => m.id)).toEqual(["m2", "m1"]);
    expect(insertMessage(once, sent)).toBe(once);
  });

  it("ignores an answer that is not a full message", () => {
    expect(insertMessage(data, { id: "m3" } as Message)).toBe(data);
  });
});

describe("groupTimeline", () => {
  it("adds a separator per day and groups a run from the same side", () => {
    const rows = groupTimeline(
      [
        item({ id: "a", occurred_at: "2026-12-16T10:00:00Z" }),
        item({ id: "b", occurred_at: "2026-12-17T10:00:00Z" }),
        item({ id: "c", occurred_at: "2026-12-17T10:02:00Z" }),
        item({ id: "d", occurred_at: "2026-12-17T10:03:00Z", direction: "outbound" }),
        item({ id: "e", occurred_at: "2026-12-17T10:30:00Z", direction: "outbound" }),
      ],
      new Date("2026-12-17T12:00:00Z"),
    );
    expect(rows.map((row) => (row.kind === "day" ? row.label : row.key))).toEqual([
      "Yesterday",
      "m-a",
      "Today",
      "m-b",
      "m-c",
      "m-d",
      "m-e",
    ]);
    const flags = rows.flatMap((row) =>
      row.kind === "item"
        ? [`${row.key}:${row.groupStart ? "S" : ""}${row.groupEnd ? "E" : ""}`]
        : [],
    );
    // b and c share a group; d starts a new side; e is too long after d.
    expect(flags).toEqual(["m-a:SE", "m-b:S", "m-c:E", "m-d:SE", "m-e:SE"]);
  });

  it("labels older days with a date", () => {
    expect(dayLabel("2026-12-01T10:00:00Z", new Date("2026-12-17T12:00:00Z"))).not.toMatch(
      /Today|Yesterday/,
    );
  });
});

describe("deliveryTick", () => {
  it("follows Meta's status, and never claims sent before Meta accepted it", () => {
    expect(deliveryTick(message())).toBeNull();
    const out = (overrides: Partial<Message>) =>
      deliveryTick(message({ direction: "outbound", ...overrides }));
    expect(out({ processing_state: "queued" })).toBe("pending");
    expect(out({ processing_state: "accepted_by_meta" })).toBe("sent");
    expect(out({ provider_status: "delivered" })).toBe("delivered");
    expect(out({ provider_status: "read" })).toBe("read");
    expect(out({ processing_state: "rejected" })).toBe("failed");
    expect(out({ failed_at: "2026-12-17T10:00:00Z" })).toBe("failed");
  });
});

describe("templates", () => {
  it("fills the preview with what has been typed and keeps empty placeholders", () => {
    expect(fillTemplate(template("Hi {{1}}, order {{2}} ships"), { 1: "Ali" })).toBe(
      "Hi Ali, order {{2}} ships",
    );
  });

  it("filters by name and language", () => {
    const list = [template("x"), { ...template("y"), id: "u", name: "welcome", language: "ur" }];
    expect(filterTemplates(list, "order").map((t) => t.name)).toEqual(["order_update"]);
    expect(filterTemplates(list, "ur").map((t) => t.name)).toEqual(["welcome"]);
    expect(filterTemplates(list, "")).toHaveLength(2);
  });
});

describe("composer keys", () => {
  const key = (
    overrides: Partial<{
      key: string;
      shiftKey: boolean;
      metaKey: boolean;
      ctrlKey: boolean;
      isComposing: boolean;
    }>,
  ) => ({
    key: "Enter",
    shiftKey: false,
    metaKey: false,
    ctrlKey: false,
    ...overrides,
    nativeEvent: { isComposing: overrides.isComposing ?? false } as KeyboardEvent,
  });

  it("sends on Enter, new line on Shift+Enter, and ⌘/Ctrl+Enter always sends", () => {
    expect(isSubmitKey(key({}), true)).toBe(true);
    expect(isSubmitKey(key({ shiftKey: true }), true)).toBe(false);
    expect(isSubmitKey(key({}), false)).toBe(false);
    expect(isSubmitKey(key({ metaKey: true }), false)).toBe(true);
    expect(isSubmitKey(key({ isComposing: true }), true)).toBe(false); // IME still composing
  });
});

describe("shortcuts", () => {
  it("maps keys to actions", () => {
    expect(shortcutFor({ key: "j", shiftKey: false })).toBe("next");
    expect(shortcutFor({ key: "E", shiftKey: true })).toBe("reopen");
    expect(shortcutFor({ key: "e", shiftKey: false })).toBe("resolve");
    expect(shortcutFor({ key: "x", shiftKey: false })).toBeNull();
  });

  it("is off in fields and menus", () => {
    const input = document.createElement("textarea");
    const menu = document.createElement("div");
    menu.setAttribute("role", "menu");
    const inMenu = document.createElement("button");
    menu.append(inMenu);
    expect(isTypingTarget(input)).toBe(true);
    expect(isTypingTarget(inMenu)).toBe(true);
    expect(isTypingTarget(document.body)).toBe(false);
  });
});

describe("handleHint", () => {
  it("does not refetch the conversation while your change is in flight", async () => {
    const client = new QueryClient();
    const spy = vi.spyOn(client, "invalidateQueries");
    vi.spyOn(client, "isMutating").mockImplementation(({ mutationKey } = {}) =>
      JSON.stringify(mutationKey) === JSON.stringify(inboxKeys.changes("org1")) ? 1 : 0,
    );
    client.setQueryData(inboxKeys.conversation("org1", "c1"), conversation({ status: "pending" }));
    client.setQueryData(inboxKeys.messages("org1", "c1"), { pages: [], pageParams: [] });
    const conversationQuery = client
      .getQueryCache()
      .find({ queryKey: inboxKeys.conversation("org1", "c1"), exact: true });
    const messagesQuery = client
      .getQueryCache()
      .find({ queryKey: inboxKeys.messages("org1", "c1"), exact: true });

    handleHint(client, "org1", { id: "h1", type: "conversation.updated", entity_id: "c1", ts: "" });

    expect(spy).toHaveBeenCalledTimes(1);
    expect(conversationQuery?.state.isInvalidated).toBe(false);
    expect(messagesQuery?.state.isInvalidated).toBe(true);
  });

  it("refreshes the whole inbox otherwise", () => {
    const client = new QueryClient();
    client.setQueryData(inboxKeys.conversation("org1", "c1"), conversation());
    handleHint(client, "org1", { id: "h1", type: "conversation.updated", entity_id: "c1", ts: "" });
    expect(
      client.getQueryCache().find({ queryKey: inboxKeys.conversation("org1", "c1"), exact: true })
        ?.state.isInvalidated,
    ).toBe(true);
  });
});

describe("formatFileSize", () => {
  it("rounds to a readable unit", () => {
    expect(formatFileSize(820)).toBe("820 B");
    expect(formatFileSize(14_000)).toBe("14 KB");
    expect(formatFileSize(2_500_000)).toBe("2.4 MB");
  });
});
