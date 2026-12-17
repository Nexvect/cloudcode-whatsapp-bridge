import { describe, expect, it } from "vitest";

import type { HistoryEvent, Message, Note, Template } from "@/features/inbox/api";
import { parseHint, reconnectDelay } from "@/features/inbox/live";
import {
  buildTimeline,
  deliveryLabel,
  describeEvent,
  messageText,
  templateBodyParameters,
} from "@/features/inbox/timeline";

const message = (overrides: Partial<Message> = {}): Message => ({
  id: "m1",
  conversation_id: "c1",
  direction: "outbound",
  source: "inbox_agent",
  message_type: "text",
  content: { body: "Hello" },
  wamid: null,
  reply_to_wamid: null,
  occurred_at: "2026-12-17T10:00:00Z",
  processing_state: "queued",
  provider_status: null,
  attempt_count: 0,
  sent_at: null,
  delivered_at: null,
  read_at: null,
  failed_at: null,
  last_error_code: null,
  created_by_user_id: "u1",
  media: null,
  ...overrides,
});

const note: Note = {
  id: "n1",
  conversation_id: "c1",
  author_user_id: "u1",
  author_name: "Sara",
  body: "VIP",
  created_at: "2026-12-17T10:01:00Z",
};

const event: HistoryEvent = {
  id: "e1",
  conversation_id: "c1",
  event_type: "assigned",
  actor_type: "user",
  actor_user_id: "u1",
  actor_name: "Sara",
  from_value: null,
  to_value: "u2",
  reason: null,
  created_at: "2026-12-17T09:59:00Z",
};

describe("buildTimeline", () => {
  it("merges messages, notes and history oldest first", () => {
    const items = buildTimeline([message()], [note], [event]);
    expect(items.map((item) => item.kind)).toEqual(["event", "message", "note"]);
  });
});

describe("deliveryLabel", () => {
  it("never says sent before Meta accepted the message", () => {
    expect(deliveryLabel(message({ processing_state: "queued" }))).toBe("Sending");
    expect(deliveryLabel(message({ processing_state: "sending" }))).toBe("Sending");
    expect(deliveryLabel(message({ processing_state: "unknown_outcome" }))).toMatch(/Unknown/);
    expect(deliveryLabel(message({ processing_state: "accepted_by_meta" }))).toBe("Sent");
  });

  it("uses Meta's own status once it arrives", () => {
    const accepted = { processing_state: "accepted_by_meta" as const };
    expect(deliveryLabel(message({ ...accepted, provider_status: "delivered" }))).toBe("Delivered");
    expect(deliveryLabel(message({ ...accepted, provider_status: "read" }))).toBe("Read");
    expect(deliveryLabel(message({ ...accepted, provider_status: "failed" }))).toBe("Failed");
  });

  it("shows nothing for customer messages", () => {
    expect(deliveryLabel(message({ direction: "inbound", processing_state: null }))).toBeNull();
  });
});

describe("message text and history", () => {
  it("labels media and templates", () => {
    expect(messageText(message())).toBe("Hello");
    expect(messageText(message({ message_type: "image", content: { caption: "Receipt" } }))).toBe(
      "[image] Receipt",
    );
    expect(messageText(message({ message_type: "template", content: { name: "welcome" } }))).toBe(
      "Template: welcome",
    );
  });

  it("describes who did what", () => {
    expect(describeEvent(event)).toBe("Assigned · Sara");
    expect(
      describeEvent({
        ...event,
        event_type: "reopened",
        actor_type: "system",
        actor_name: null,
        reason: "customer_replied",
      }),
    ).toBe("Reopened · System (the customer wrote)");
  });
});

describe("templateBodyParameters", () => {
  it("lists each placeholder once, in order", () => {
    const template = {
      components: [
        { type: "HEADER", text: "{{9}}" },
        { type: "BODY", text: "Hi {{1}}, order {{2}} for {{1}}" },
      ],
    } as unknown as Template;
    expect(templateBodyParameters(template)).toEqual(["1", "2"]);
  });
});

describe("live helpers", () => {
  it("backs off and caps the reconnect delay", () => {
    expect(reconnectDelay(0, () => 0.5)).toBe(1000);
    expect(reconnectDelay(3, () => 0.5)).toBe(8000);
    expect(reconnectDelay(20, () => 0.5)).toBe(30000);
  });

  it("reads hints and ignores junk", () => {
    expect(parseHint('{"id":"1","type":"conversation.updated","entity_id":"c1","ts":"x"}')).toEqual(
      { id: "1", type: "conversation.updated", entity_id: "c1", ts: "x" },
    );
    expect(parseHint("not json")).toBeNull();
    expect(parseHint('{"type":1}')).toBeNull();
  });
});
