/**
 * Pure helpers for the automation pages: labels, defaults for new conditions and actions,
 * one-line summaries, and moving a rule up or down. No React here, so they are easy to test.
 */
import type { Action, Condition, Trigger } from "@/features/automation/api";

export type ConditionType = Condition["type"];
export type ActionType = Action["type"];

export const TRIGGER_LABELS: Record<Trigger, string> = {
  message_received: "Any customer message",
  conversation_opened: "A new conversation (first message)",
  conversation_reopened: "A resolved conversation is reopened",
  no_reply: "No reply for a while",
};

export const CONDITION_LABELS: Record<ConditionType, string> = {
  keywords: "Message has keywords",
  regex: "Message matches a pattern",
  business_hours: "Time is inside or outside opening hours",
  contact_tags: "Contact has tags",
  first_message: "First message from this customer",
  message_type: "Message type",
};

export const ACTION_LABELS: Record<ActionType, string> = {
  reply_text: "Reply with text",
  reply_template: "Reply with a template",
  assign_team: "Move to a team",
  assign_user: "Assign to a person",
  add_tags: "Tag the contact",
  add_note: "Add an internal note",
  notify: "Notify people",
};

/** What one run of the trigger is about, for sentences like "acts on every message". */
export function triggerNoun(trigger: Trigger): string {
  return trigger === "message_received"
    ? "message"
    : trigger === "no_reply"
      ? "wait without a reply"
      : "conversation";
}

const TRIGGER_PHRASES: Record<Trigger, string> = {
  message_received: "When a customer sends a message",
  conversation_opened: "When a new conversation starts",
  conversation_reopened: "When a resolved conversation is reopened",
  no_reply: "When a customer waits without a reply",
};

/** The rule in one plain sentence, e.g. "When a customer sends a message and 2 conditions hold, do 1 thing." */
export function describeRule({
  trigger,
  noReplyMinutes,
  conditions,
  actions,
}: {
  trigger: Trigger;
  noReplyMinutes: number | null;
  conditions: number;
  actions: number;
}): string {
  let when = TRIGGER_PHRASES[trigger];
  if (trigger === "no_reply" && noReplyMinutes) {
    when += ` for ${noReplyMinutes} minute${noReplyMinutes === 1 ? "" : "s"}`;
  }
  const ifPart =
    conditions === 0
      ? ""
      : conditions === 1
        ? " and its condition holds"
        : ` and all ${conditions} conditions hold`;
  const thenPart =
    actions === 0 ? "do nothing yet" : `do ${actions} thing${actions === 1 ? "" : "s"}`;
  return `${when}${ifPart}, ${thenPart}.`;
}

/** These read the customer's message, so a "no reply" rule cannot use them. */
const MESSAGE_CONDITIONS: ReadonlySet<ConditionType> = new Set([
  "keywords",
  "regex",
  "message_type",
]);

export const MAX_ACTIONS = 5;
export const MAX_CONDITIONS = 10;

export function conditionTypesFor(trigger: Trigger): ConditionType[] {
  const all = Object.keys(CONDITION_LABELS) as ConditionType[];
  if (trigger !== "no_reply") return all;
  return all.filter((type) => !MESSAGE_CONDITIONS.has(type) && type !== "first_message");
}

export const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;

export function newCondition(type: ConditionType): Condition {
  switch (type) {
    case "keywords":
      return { type, keywords: [""], mode: "contains", case_sensitive: false };
    case "regex":
      return { type, pattern: "", case_sensitive: false };
    case "business_hours":
      return {
        type,
        timezone: browserTimeZone(),
        windows: [{ days: ["mon", "tue", "wed", "thu", "fri"], start: "09:00", end: "17:00" }],
        inside: true,
      };
    case "contact_tags":
      return { type, tag_ids: [], match: "any" };
    case "first_message":
      return { type, value: true };
    case "message_type":
      return { type, message_types: ["text"] };
  }
}

export function newAction(type: ActionType): Action {
  switch (type) {
    case "reply_text":
      return { type, text: "" };
    case "reply_template":
      return { type, template_id: "", body_parameters: [] };
    case "assign_team":
      return { type, team_id: "" };
    case "assign_user":
      return { type, user_id: "" };
    case "add_tags":
      return { type, tag_ids: [] };
    case "add_note":
      return { type, text: "" };
    case "notify":
      return { type, message: "", user_ids: [], team_ids: [] };
  }
}

export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** "a, b ,, c" → ["a", "b", "c"] */
export function splitList(text: string): string[] {
  return text
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
}

export type Names = {
  teams: Map<string, string>;
  users: Map<string, string>;
  tags: Map<string, string>;
};

const nameOf = (names: Map<string, string>, id: string) => names.get(id) ?? "(removed)";

export function describeCondition(condition: Condition, names: Names): string {
  switch (condition.type) {
    case "keywords":
      return `Message ${condition.mode === "exact" ? "is" : condition.mode === "starts_with" ? "starts with" : "contains"} ${condition.keywords.map((word) => `"${word}"`).join(" or ")}`;
    case "regex":
      return `Message matches /${condition.pattern}/`;
    case "business_hours":
      return `${condition.inside === false ? "Outside" : "Inside"} opening hours (${condition.timezone})`;
    case "contact_tags":
      return `Contact has ${condition.match ?? "any"} of: ${condition.tag_ids.map((id) => nameOf(names.tags, id)).join(", ")}`;
    case "first_message":
      return condition.value === false ? "Not the first message" : "First message";
    case "message_type":
      return `Message is ${condition.message_types.join(" or ")}`;
  }
}

export function describeAction(action: Action, names: Names): string {
  switch (action.type) {
    case "reply_text":
      return `Reply: "${action.text}"`;
    case "reply_template":
      return "Reply with a template";
    case "assign_team":
      return `Move to ${nameOf(names.teams, action.team_id)}`;
    case "assign_user":
      return `Assign to ${nameOf(names.users, action.user_id)}`;
    case "add_tags":
      return `Tag: ${action.tag_ids.map((id) => nameOf(names.tags, id)).join(", ")}`;
    case "add_note":
      return "Add a note";
    case "notify":
      return "Notify people";
  }
}

/** The rule order after moving the rule at `index` by `delta` places (clamped). */
export function moveRule(ids: readonly string[], index: number, delta: number): string[] {
  const order = [...ids];
  const target = Math.max(0, Math.min(order.length - 1, index + delta));
  if (index < 0 || index >= order.length || target === index) return order;
  const [moved] = order.splice(index, 1);
  order.splice(target, 0, moved as string);
  return order;
}

/** Human words for the reasons the backend gives (`details.reason`). */
export const REASON_LABELS: Record<string, string> = {
  manual_takeover: "Someone has taken this conversation over",
  cooldown: "This rule acted on the conversation a moment ago",
  conversation_hourly_limit: "Rules already acted on this conversation many times this hour",
  no_reply_minutes_mismatch: "Set the minutes for a no-reply rule, and only for it",
  condition_needs_message: "This condition reads the message, which a no-reply rule does not have",
  phone_number_not_found: "One of the numbers no longer exists",
  team_not_found: "The team no longer exists",
  user_not_found: "The person is no longer a member",
  tag_not_found: "A tag no longer exists",
  template_not_found: "The template no longer exists",
  not_in_team: "The person is not in the conversation's team",
};

/** What the rule editor holds before it becomes a request. */
export type RuleDraftCheck = {
  name: string;
  trigger: Trigger;
  noReplyMinutes: string;
  cooldownSeconds: string;
  conditions: Condition[];
  actions: Action[];
};

export type RuleProblem = { key: string; message: string; fieldId: string };

export const RULE_NAME_ID = "rule-name";
export const RULE_NO_REPLY_ID = "rule-no-reply-minutes";
export const RULE_COOLDOWN_ID = "rule-cooldown";
export const RULE_ACTIONS_ID = "rule-actions";
export const conditionId = (index: number) => `rule-condition-${index}`;
export const actionId = (index: number) => `rule-action-${index}`;

const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

function wholeNumberIn(text: string, min: number, max: number): boolean {
  if (!/^\d+$/.test(text.trim())) return false;
  const value = Number(text);
  return value >= min && value <= max;
}

function conditionProblem(condition: Condition, validZone: (name: string) => boolean) {
  switch (condition.type) {
    case "keywords":
      return condition.keywords.some((keyword) => keyword.trim())
        ? null
        : "add at least one keyword.";
    case "regex":
      return condition.pattern.trim() ? null : "enter a pattern.";
    case "business_hours":
      if (!condition.timezone.trim() || !validZone(condition.timezone))
        return "choose a time zone from the list, like Asia/Karachi.";
      for (const window of condition.windows) {
        if (window.days.length === 0) return "tick at least one day for each set of hours.";
        if (!TIME.test(window.start) || !TIME.test(window.end))
          return "enter opening and closing times like 09:00.";
        if (window.start === window.end) return "opening and closing times must differ.";
      }
      return null;
    case "contact_tags":
      return condition.tag_ids.length ? null : "tick at least one tag.";
    case "message_type":
      return condition.message_types.length ? null : "name at least one message type.";
    case "first_message":
      return null;
  }
}

function actionProblem(action: Action) {
  switch (action.type) {
    case "reply_text":
      return action.text.trim() ? null : "write the reply.";
    case "reply_template":
      return action.template_id ? null : "choose a template.";
    case "assign_team":
      return action.team_id ? null : "choose a team.";
    case "assign_user":
      return action.user_id ? null : "choose a person.";
    case "add_tags":
      return action.tag_ids.length ? null : "tick at least one tag.";
    case "add_note":
      return action.text.trim() ? null : "write the note.";
    case "notify":
      if (!action.message.trim()) return "write the message.";
      return (action.user_ids ?? []).length + (action.team_ids ?? []).length
        ? null
        : "tick at least one person or team to tell.";
  }
}

/**
 * Everything that stops a rule from saving, in page order, each pointing at the part to fix.
 * It mirrors the server's checks so most mistakes show before anything is sent.
 */
export function ruleProblems(
  draft: RuleDraftCheck,
  validZone: (name: string) => boolean = () => true,
): RuleProblem[] {
  const problems: RuleProblem[] = [];
  if (!draft.name.trim())
    problems.push({ key: "name", message: "Give the rule a name.", fieldId: RULE_NAME_ID });
  if (draft.trigger === "no_reply" && !wholeNumberIn(draft.noReplyMinutes, 1, 10080))
    problems.push({
      key: "noReplyMinutes",
      message: "Enter how many minutes to wait, from 1 to 10080 (a week).",
      fieldId: RULE_NO_REPLY_ID,
    });
  draft.conditions.forEach((condition, index) => {
    const problem = conditionProblem(condition, validZone);
    if (problem)
      problems.push({
        key: `condition-${index}`,
        message: `Condition ${index + 1} (${CONDITION_LABELS[condition.type]}): ${problem}`,
        fieldId: conditionId(index),
      });
  });
  if (draft.actions.length === 0)
    problems.push({
      key: "actions",
      message: "Add at least one action.",
      fieldId: RULE_ACTIONS_ID,
    });
  draft.actions.forEach((action, index) => {
    const problem = actionProblem(action);
    if (problem)
      problems.push({
        key: `action-${index}`,
        message: `Action ${index + 1} (${ACTION_LABELS[action.type]}): ${problem}`,
        fieldId: actionId(index),
      });
  });
  const count = (types: ActionType[]) =>
    draft.actions.filter((action) => types.includes(action.type)).length;
  if (count(["reply_text", "reply_template"]) > 1)
    problems.push({
      key: "oneReply",
      message: "A rule can send one reply at most. Remove the extra reply.",
      fieldId: RULE_ACTIONS_ID,
    });
  if (count(["assign_team"]) > 1)
    problems.push({
      key: "oneTeam",
      message: "A rule can assign one team at most.",
      fieldId: RULE_ACTIONS_ID,
    });
  if (count(["assign_user"]) > 1)
    problems.push({
      key: "oneUser",
      message: "A rule can assign one person at most.",
      fieldId: RULE_ACTIONS_ID,
    });
  if (!wholeNumberIn(draft.cooldownSeconds, 0, 86400))
    problems.push({
      key: "cooldown",
      message: "Enter a wait from 0 to 86400 seconds (a day).",
      fieldId: RULE_COOLDOWN_ID,
    });
  return problems;
}
