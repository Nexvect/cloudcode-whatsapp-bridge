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
