import { ApiError } from "@/lib/api/client";

/**
 * Turn any thrown error into words a non-developer can act on: what happened and what to do
 * next. No codes, no stack traces, no "request is not valid". The request id is kept apart so
 * a toast can offer "Copy reference" for support without making it the message.
 *
 * Order of precedence: field errors of a 422 → a known `details.reason` → a known `code` →
 * the HTTP status → the server's own message (domain errors such as "This phone number already
 * belongs to another contact." are already written for people) → a safe default.
 */
export type FriendlyError = {
  /** One or two sentences for the person. */
  message: string;
  /** Per-field messages from a 422, keyed by field path ("name", "steps.0.body"). */
  fieldErrors: Record<string, string>;
  /** Trying the same thing again may work (network, server or rate limit). */
  retryable: boolean;
  /** The backend request id, for "Copy reference". Null when there is none. */
  requestId: string | null;
};

const SERVER_PROBLEM = "Something went wrong on our side. Try again in a moment.";
const OFFLINE = "You seem to be offline. Check your connection and try again.";
const UNREACHABLE = "We couldn't reach the server. Check your connection and try again.";
const UNKNOWN = "Something went wrong. Try again, and refresh the page if it keeps happening.";
const STALE_PAGE = "This page is out of date. Refresh it and try again.";
const SIGNED_OUT = "You've been signed out. Sign in again to carry on.";
const NO_PERMISSION = "You don't have permission to do this. Ask an admin if you need it.";
const CHANGED_ELSEWHERE = "Someone else changed this. Refresh to see the latest, then try again.";
const TOO_LARGE = "This is too large to upload. Try a smaller file.";
const SLOW_DOWN = "Too many attempts. Wait a minute and try again.";

/** Codes whose server wording is too technical or too vague; replaced with plain words. */
const CODE_MESSAGES: Record<string, string> = {
  AUTHENTICATION_REQUIRED: SIGNED_OUT,
  PERMISSION_DENIED: NO_PERMISSION,
  NOT_FOUND: "We couldn't find this. It may have been deleted or moved.",
  METHOD_NOT_ALLOWED: STALE_PAGE,
  CONFLICT: CHANGED_ELSEWHERE,
  IDEMPOTENCY_KEY_REUSED: "This was already sent. Refresh to see the latest.",
  IDEMPOTENCY_REQUEST_IN_PROGRESS: "This is still being processed. Wait a moment, then refresh.",
  PAYLOAD_TOO_LARGE: TOO_LARGE,
  RATE_LIMITED: SLOW_DOWN,
  TEMPORARILY_UNAVAILABLE: "This is briefly unavailable. Try again in a moment.",
  STORAGE_UNAVAILABLE: "Files can't be saved right now. Try again in a moment.",
  INTERNAL_ERROR: SERVER_PROBLEM,
  UNEXPECTED_RESPONSE: SERVER_PROBLEM,
  STREAM_TICKET_INVALID: "Live updates stopped. Refresh the page to turn them back on.",
  AUTOMATION_REORDER_MISMATCH:
    "The list of rules changed while you were sorting. Refresh and try again.",
  ILLEGAL_STATE_TRANSITION:
    "This can't be done right now. Refresh to see the connection's latest state.",
  MESSAGE_NOT_AWAITING_DECISION: "This message already has an outcome. Refresh to see it.",
  CUSTOM_FIELD_VALUE_INVALID:
    "One of the custom field values doesn't fit its type. Check the fields and try again.",
  IMPORT_MAPPING_INVALID: "Check how the columns are matched, then try again.",
  AUTOMATION_ACTION_NOT_POSSIBLE: "This action can't be done for this conversation.",
  META_API_ERROR: "WhatsApp didn't accept this. Try again in a moment.",
  META_OUTCOME_UNKNOWN: "We're not sure WhatsApp received this. Check before you try again.",
  META_TEMPORARILY_UNAVAILABLE: "WhatsApp is briefly unavailable. Try again in a moment.",
};

/** `details.reason` values the backend sends alongside a generic code. */
const REASON_MESSAGES: Record<string, string> = {
  // Contact import file problems (IMPORT_FILE_INVALID)
  CSV_NOT_UTF8:
    'The file isn\'t saved as UTF-8. In your spreadsheet app, save it as "CSV UTF-8" and upload it again.',
  CSV_EMPTY: "The file is empty. Add a header row and some contacts, then upload it again.",
  CSV_MALFORMED:
    "The file couldn't be read as a CSV. Save it from your spreadsheet app as CSV and try again.",
  CSV_HEADER_EMPTY_NAME:
    "A column in the first row has no name. Give every column a heading and try again.",
  CSV_HEADER_DUPLICATE_NAME: "Two columns have the same heading. Rename one and try again.",
  CSV_HEADER_TOO_LONG: "A column heading is too long. Shorten it and try again.",
  CSV_CELL_TOO_LONG: "A cell in the file is too long. Shorten it and try again.",
  CSV_ROW_TOO_MANY_CELLS:
    "A row has more cells than there are columns. Check for stray commas and try again.",
  CSV_TOO_MANY_COLUMNS:
    "The file has too many columns. Remove the ones you don't need and try again.",
  no_phone_column: "Choose which column holds the phone numbers.",
  unknown_column: "A column you matched isn't in the file any more. Upload it again.",
  empty_file: "The file is empty. Add some contacts and upload it again.",
  // Sending
  window_closed: "The 24-hour reply window has closed. Send an approved template instead.",
  template_not_approved: "This template isn't approved by WhatsApp yet. Pick an approved one.",
  template_not_found: "This template no longer exists in WhatsApp. Pick another one.",
  template_other_account:
    "This template belongs to a different WhatsApp account. Pick one from this number's account.",
  template_changed: "This template changed in WhatsApp. Pick it again to see the latest version.",
  template_header_not_supported_yet: "Templates with a media header can't be sent from here yet.",
  template_button_parameters_not_supported_yet:
    "Templates with button variables can't be sent from here yet.",
  recipient_has_no_phone_number: "This contact has no phone number to send to.",
  message_type_not_supported: "This kind of message can't be sent yet.",
  organization_inactive: "Sending is turned off for this organization. Contact support.",
  sender_unavailable: "The sending number can't send right now. Check it under WhatsApp numbers.",
  sender_quality_low: "The sending number's quality rating is too low to send right now.",
  // Inbox and teams
  agents_claim_or_release_only:
    "Agents can only take or let go of conversations. Ask a manager to reassign it.",
  only_managers_move_teams: "Only managers can move a conversation to another team.",
  cannot_handle_inbox: "This person doesn't handle the inbox, so they can't be assigned.",
  not_in_team: "This person isn't in the conversation's team.",
  not_an_active_member: "This person is no longer an active member.",
  // Contacts
  same_contact: "Pick two different contacts to merge.",
  already_merged: "One of these contacts was already merged. Refresh to see the latest.",
  // Bulk
  finish_or_cancel_the_run_first: "Finish or cancel the current run first.",
  scheduled_at_needs_timezone: "Choose a time zone for the scheduled time.",
  scheduled_too_far_ahead: "That's too far ahead. Pick a date closer to today.",
  repeated_target: "The same person or team is listed twice. Remove the extra one.",
};

/** Plain words for the developer-style messages inside a 422's `details.errors`. */
const VALUE_ERROR_MESSAGES: Record<string, string> = {
  "use 24-hour HH:MM": "Enter a time like 09:30 or 17:00.",
  "start and end must differ": "The start and end times can't be the same.",
  "unknown time zone (use an IANA name like Asia/Karachi)":
    "Choose a time zone from the list, like Asia/Karachi.",
  "a rule is listed twice": "A rule appears twice. Refresh and try again.",
  "a rule can send at most one reply": "A rule can send only one reply.",
  "a rule can assign one team at most": "A rule can assign only one team.",
  "a rule can assign one person at most": "A rule can assign only one person.",
  "name at least one user or team to notify": "Choose at least one person or team to notify.",
  "pick all contacts, at least one tag or at least one contact":
    "Choose who to send to: everyone, a tag, or some contacts.",
};

function sentence(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return trimmed;
  const capital = trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
  return /[.!?]$/.test(capital) ? capital : `${capital}.`;
}

/** One pydantic error (`type` + `msg`) in plain words. */
export function friendlyFieldMessage(type: string, msg: string): string {
  const message = msg.replace(/^(Value|Assertion) error, /, "");
  if (VALUE_ERROR_MESSAGES[message]) return VALUE_ERROR_MESSAGES[message];
  const number = /(-?\d+(?:\.\d+)?)/.exec(message)?.[1];
  switch (type) {
    case "missing":
      return "This is required.";
    case "string_too_short":
      return !number || number === "1"
        ? "This can't be empty."
        : `Use at least ${number} characters.`;
    case "string_too_long":
      return number ? `Keep this to ${number} characters or fewer.` : "This is too long.";
    case "too_short":
      return !number || number === "1" ? "Add at least one." : `Add at least ${number}.`;
    case "too_long":
      return number ? `Add no more than ${number}.` : "There are too many.";
    case "greater_than_equal":
      return number ? `Enter ${number} or more.` : "This number is too small.";
    case "greater_than":
      return number ? `Enter a number above ${number}.` : "This number is too small.";
    case "less_than_equal":
      return number ? `Enter ${number} or less.` : "This number is too big.";
    case "less_than":
      return number ? `Enter a number below ${number}.` : "This number is too big.";
    case "int_parsing":
    case "int_type":
    case "int_from_float":
      return "Enter a whole number.";
    case "float_parsing":
    case "float_type":
      return "Enter a number.";
    case "bool_parsing":
    case "bool_type":
      return "Choose yes or no.";
    case "enum":
    case "literal_error":
      return "Choose one of the options.";
    case "datetime_parsing":
    case "datetime_from_date_parsing":
    case "date_parsing":
    case "date_from_datetime_parsing":
      return "Enter a valid date.";
    case "uuid_parsing":
    case "uuid_type":
    case "extra_forbidden":
      return STALE_PAGE;
    case "string_pattern_mismatch":
      return "This isn't in the right format.";
    case "url_parsing":
    case "url_type":
      return "Enter a full web address, starting with https://.";
    default:
      if (/email/i.test(message)) return "Enter a valid email address, like name@example.com.";
      return sentence(message) || "This isn't valid.";
  }
}

type RawFieldError = { loc?: unknown; msg?: unknown; type?: unknown };

/** Field errors of a 422, keyed by path without the leading "body" / "query" / "path". */
export function fieldErrorsFrom(details: Record<string, unknown>): Record<string, string> {
  const errors = Array.isArray(details.errors) ? (details.errors as RawFieldError[]) : [];
  const result: Record<string, string> = {};
  for (const error of errors) {
    const loc = Array.isArray(error.loc) ? error.loc.map(String) : [];
    const rest = ["body", "query", "path"].includes(loc[0] ?? "") ? loc.slice(1) : loc;
    // Drop pydantic's internal location parts, like "function-after[...]" or a union's tag.
    const key = rest.filter((part) => !/[[\]()-]/.test(part)).join(".") || "_";
    if (result[key]) continue;
    result[key] = friendlyFieldMessage(String(error.type ?? ""), String(error.msg ?? ""));
  }
  return result;
}

/** "steps.0.time_zone" → "Time zone". */
export function fieldLabel(path: string): string {
  const last =
    path
      .split(".")
      .filter((part) => part !== "_" && !/^\d+$/.test(part))
      .pop() ?? "";
  const words = last.replace(/_id$/, "").replaceAll("_", " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "";
}

function validationMessage(fieldErrors: Record<string, string>): string {
  const entries = Object.entries(fieldErrors);
  if (entries.length === 0) return "Some details need fixing. Check the form and try again.";
  const lines = entries.slice(0, 3).map(([path, message]) => {
    const label = fieldLabel(path);
    return label ? `${label}: ${message}` : message;
  });
  const more = entries.length > 3 ? ` And ${entries.length - 3} more.` : "";
  return `${lines.join(" ")}${more}`;
}

function isNetworkFailure(error: unknown): boolean {
  return error instanceof TypeError && /fetch|network|load failed|connection/i.test(error.message);
}

export function describeError(error: unknown): FriendlyError {
  if (!(error instanceof ApiError)) {
    const offline = typeof navigator !== "undefined" && navigator.onLine === false;
    const message = offline ? OFFLINE : isNetworkFailure(error) ? UNREACHABLE : UNKNOWN;
    return { message, fieldErrors: {}, retryable: true, requestId: null };
  }

  const { status, code, details, requestId } = error;
  const reason = typeof details.reason === "string" ? details.reason : null;
  const retryable = status >= 500 || status === 408 || status === 429;
  const base = { fieldErrors: {}, retryable, requestId };

  if (code === "VALIDATION_ERROR" && Array.isArray(details.errors)) {
    const fieldErrors = fieldErrorsFrom(details);
    return { ...base, message: validationMessage(fieldErrors), fieldErrors };
  }
  if (reason && REASON_MESSAGES[reason]) return { ...base, message: REASON_MESSAGES[reason] };
  if (reason?.startsWith("template_")) {
    return { ...base, message: "This template can't be sent right now. Pick another one." };
  }
  if (CODE_MESSAGES[code]) return { ...base, message: CODE_MESSAGES[code] };
  if (status >= 500) return { ...base, message: SERVER_PROBLEM };
  if (status === 429) return { ...base, message: SLOW_DOWN };
  if (code === "VALIDATION_ERROR" && error.message === "The request is not valid.") {
    return { ...base, message: validationMessage({}) };
  }

  const own = sentence(error.message ?? "");
  if (status === 404) {
    const message = /deleted|moved/i.test(own)
      ? own
      : `${own || "We couldn't find this."} It may have been deleted.`;
    return { ...base, message };
  }
  if (own && !/Idempotency-Key|^[A-Z][a-z]+( [A-Z][a-z]+)*\.$/.test(own)) {
    return { ...base, message: own };
  }
  // An empty message, or a bare HTTP phrase like "Bad Request.": fall back on the status.
  if (status === 401) return { ...base, message: SIGNED_OUT };
  if (status === 403) return { ...base, message: NO_PERMISSION };
  if (status === 409) return { ...base, message: CHANGED_ELSEWHERE };
  if (status === 413) return { ...base, message: TOO_LARGE };
  return { ...base, message: STALE_PAGE };
}

/** Turn any thrown error into a sentence or two a person can act on. */
export function errorMessage(error: unknown): string {
  return describeError(error).message;
}
