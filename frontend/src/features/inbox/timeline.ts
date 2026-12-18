/**
 * Pure helpers for the conversation view: merge messages, notes and history into one timeline,
 * and describe a message's delivery honestly (spec section 20.3: never "sent" before Meta has
 * accepted it).
 */
import type { HistoryEvent, Message, Note, Template } from "@/features/inbox/api";

export type TimelineItem =
  | { kind: "message"; at: string; message: Message }
  | { kind: "note"; at: string; note: Note }
  | { kind: "event"; at: string; event: HistoryEvent };

/** Oldest first, so the newest item sits next to the composer. */
export function buildTimeline(
  messages: readonly Message[],
  notes: readonly Note[],
  events: readonly HistoryEvent[],
): TimelineItem[] {
  const items: TimelineItem[] = [
    ...messages.map((message) => ({ kind: "message" as const, at: message.occurred_at, message })),
    ...notes.map((note) => ({ kind: "note" as const, at: note.created_at, note })),
    ...events.map((event) => ({ kind: "event" as const, at: event.created_at, event })),
  ];
  return items.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
}

/** The words shown for a message: its text, caption, or a short label for other types. */
export function messageText(message: Message): string {
  const content = message.content;
  const text = (key: string) => (typeof content[key] === "string" ? (content[key] as string) : "");
  switch (message.message_type) {
    case "text":
      return text("body");
    case "template":
      return `Template: ${text("name") || "message"}`;
    default: {
      const caption = text("caption");
      const label = `[${message.message_type}]`;
      return caption ? `${label} ${caption}` : label;
    }
  }
}

/**
 * Delivery state of an outgoing message, from what the server knows:
 * queued/sending → "Sending", accepted by Meta → "Sent", then Meta's own delivered/read/failed.
 */
export function deliveryLabel(message: Message): string | null {
  if (message.direction !== "outbound") return null;
  if (message.provider_status === "failed" || message.failed_at) return "Failed";
  if (message.provider_status === "read") return "Read";
  if (message.provider_status === "delivered") return "Delivered";
  switch (message.processing_state) {
    case "accepted_by_meta":
      return "Sent";
    case "rejected":
    case "abandoned":
      return "Not sent";
    case "unknown_outcome":
      return "Unknown, an admin must check";
    case "retry_wait":
      return "Waiting to retry";
    case "queued":
    case "sending":
      return "Sending";
    default:
      // Messages sent from the WhatsApp Business app have no processing state of ours.
      return message.provider_status === "sent" ? "Sent" : null;
  }
}

const EVENT_LABELS: Record<HistoryEvent["event_type"], string> = {
  created: "Conversation started",
  reopened: "Reopened",
  status_changed: "Status changed",
  team_changed: "Moved to another team",
  assigned: "Assigned",
  unassigned: "Unassigned",
  automation_paused: "Automations paused",
  automation_resumed: "Automations resumed",
};

const REASON_LABELS: Record<string, string> = {
  customer_replied: "the customer wrote",
  agent_replied: "a person replied",
  routed_to_default_team: "sent to the default team",
  no_default_team: "no default team, admins only",
  not_in_new_team: "the assignee is not in the new team",
  assignee_no_longer_available: "the assignee can no longer handle it",
  manual_takeover: "taken over by hand",
};

export function describeEvent(event: HistoryEvent): string {
  const who = event.actor_type === "system" ? "System" : (event.actor_name ?? "Someone");
  let text = `${EVENT_LABELS[event.event_type]}`;
  if (event.event_type === "status_changed" && event.to_value) {
    text = `Status: ${event.from_value ?? "?"} → ${event.to_value}`;
  }
  const reason = event.reason ? (REASON_LABELS[event.reason] ?? event.reason) : null;
  return `${text} · ${who}${reason ? ` (${reason})` : ""}`;
}

/** How many `{{n}}` (or `{{name}}`) placeholders the template's body has, in order. */
export function templateBodyParameters(template: Template): string[] {
  const body = template.components.find(
    (component) => String(component.type ?? "").toUpperCase() === "BODY",
  );
  const text = typeof body?.text === "string" ? body.text : "";
  const names: string[] = [];
  for (const match of text.matchAll(/\{\{\s*([^}\s]+)\s*\}\}/g)) {
    const name = match[1] ?? "";
    if (!names.includes(name)) names.push(name);
  }
  return names;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "";
  return new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/* ── UI revamp Phase 2: bubbles, day separators and grouping ───────────────────────────── */

/** Delivery shown as WhatsApp-style ticks. `null` for inbound messages. */
export type Tick = "pending" | "sent" | "delivered" | "read" | "failed";

export function deliveryTick(message: Message): Tick | null {
  if (message.direction !== "outbound") return null;
  if (message.provider_status === "failed" || message.failed_at) return "failed";
  if (message.provider_status === "read") return "read";
  if (message.provider_status === "delivered") return "delivered";
  switch (message.processing_state) {
    case "rejected":
    case "abandoned":
      return "failed";
    case "accepted_by_meta":
      return "sent";
    case "queued":
    case "sending":
    case "retry_wait":
    case "unknown_outcome":
      return "pending";
    default:
      return message.provider_status === "sent" ? "sent" : null;
  }
}

/** Local calendar day, used to put a separator between days. */
export function dayKey(value: string): string {
  const date = new Date(value);
  return `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()}`;
}

/** "Today", "Yesterday", or a date such as "Mon, 14 Dec" (with the year when it differs). */
export function dayLabel(value: string, now: Date = new Date()): string {
  const date = new Date(value);
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const day = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diff = Math.round((today.getTime() - day.getTime()) / 86_400_000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return date.toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: date.getFullYear() === now.getFullYear() ? undefined : "numeric",
  });
}

/** "14:05" or "2:05 PM", following the browser's locale. */
export function formatClock(value: string | null | undefined): string {
  if (!value) return "";
  return new Date(value).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

/** A short time for the conversation list: clock today, weekday this week, date before. */
export function formatListTime(value: string | null | undefined, now: Date = new Date()): string {
  if (!value) return "";
  const date = new Date(value);
  const age = now.getTime() - date.getTime();
  if (dayKey(value) === dayKey(now.toISOString())) return formatClock(value);
  if (age < 6 * 86_400_000) return date.toLocaleDateString(undefined, { weekday: "short" });
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** "820 B", "14 KB", "2.4 MB". */
export function formatFileSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Messages from the same side within this gap share one group (one tail, one timestamp). */
export const GROUP_GAP_MS = 5 * 60_000;

export type TimelineRow =
  | { kind: "day"; key: string; label: string }
  | {
      kind: "item";
      key: string;
      item: TimelineItem;
      /** First and last message of a run from the same side (bubble tail and spacing). */
      groupStart: boolean;
      groupEnd: boolean;
    };

function itemKey(item: TimelineItem): string {
  if (item.kind === "message") return `m-${item.message.id}`;
  if (item.kind === "note") return `n-${item.note.id}`;
  return `e-${item.event.id}`;
}

function side(item: TimelineItem): string | null {
  return item.kind === "message" ? item.message.direction : null;
}

/** Add day separators and mark runs of messages from the same side. Input is oldest first. */
export function groupTimeline(
  items: readonly TimelineItem[],
  now: Date = new Date(),
): TimelineRow[] {
  const rows: TimelineRow[] = [];
  let lastDay = "";
  items.forEach((item, index) => {
    const day = dayKey(item.at);
    if (day !== lastDay) {
      rows.push({ kind: "day", key: `d-${day}`, label: dayLabel(item.at, now) });
      lastDay = day;
    }
    const previous = items[index - 1];
    const next = items[index + 1];
    const joins = (a: TimelineItem | undefined, b: TimelineItem | undefined) =>
      a !== undefined &&
      b !== undefined &&
      side(a) !== null &&
      side(a) === side(b) &&
      dayKey(a.at) === dayKey(b.at) &&
      Math.abs(Date.parse(b.at) - Date.parse(a.at)) <= GROUP_GAP_MS;
    rows.push({
      kind: "item",
      key: itemKey(item),
      item,
      groupStart: !joins(previous, item),
      groupEnd: !joins(item, next),
    });
  });
  return rows;
}

/** A template's body text with `{{n}}` replaced by the values typed so far (for the preview). */
export function fillTemplate(template: Template, values: Record<string, string>): string {
  const body = template.components.find(
    (component) => String(component.type ?? "").toUpperCase() === "BODY",
  );
  const text = typeof body?.text === "string" ? body.text : "";
  return text.replace(/\{\{\s*([^}\s]+)\s*\}\}/g, (whole, name: string) => {
    const value = values[name]?.trim();
    return value ? value : whole;
  });
}
