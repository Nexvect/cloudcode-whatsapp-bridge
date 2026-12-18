/**
 * Pure helpers for the CSV import wizard. The backend checks the mapping again; these only let
 * the page explain problems before anything is sent.
 */
import type { CustomField, ImportMapping } from "@/features/contacts/api";

export type TargetOption = { value: string; label: string };

const BUILT_IN: readonly TargetOption[] = [
  { value: "ignore", label: "Don't import" },
  { value: "display_name", label: "Name" },
  { value: "phone", label: "Phone number" },
  { value: "email", label: "Email" },
  { value: "opt_in_status", label: "Opt-in status" },
  { value: "tags", label: "Tags (separated by ; or |)" },
];

/** Every place a column can go: built-in fields, then the organization's active custom fields. */
export function targetOptions(fields: readonly CustomField[]): TargetOption[] {
  const custom = fields
    .filter((field) => field.archived_at === null)
    .map((field) => ({ value: `custom:${field.key}`, label: `Custom: ${field.label}` }));
  return [...BUILT_IN, ...custom];
}

/**
 * Problems that would make the backend refuse this mapping. Several columns may be phone
 * numbers (each becomes one of the contact's numbers); any other field may be used once.
 */
export function mappingProblems(columns: Record<string, string>): string[] {
  const targets = Object.values(columns);
  const problems: string[] = [];
  if (!targets.includes("phone")) {
    problems.push("Choose the column that holds phone numbers. Every contact needs one.");
  }
  const seen = new Set<string>();
  const repeated = new Set<string>();
  for (const target of targets) {
    if (target === "ignore" || target === "phone") continue;
    if (seen.has(target)) repeated.add(target);
    seen.add(target);
  }
  for (const target of repeated) {
    problems.push(`Only one column can go to "${labelFor(target)}".`);
  }
  return problems;
}

function labelFor(target: string): string {
  const builtIn = BUILT_IN.find((option) => option.value === target);
  if (builtIn) return builtIn.label;
  return target.startsWith("custom:") ? `Custom: ${target.slice("custom:".length)}` : target;
}

export type ImportChoices = {
  columns: Record<string, string>;
  updateExisting: boolean;
  defaultCountry: string;
  tagIds: string[];
};

/** Turn the wizard's choices into the body the preview and start endpoints expect. */
export function buildMapping(choices: ImportChoices): ImportMapping {
  const country = choices.defaultCountry.trim().toUpperCase();
  return {
    columns: choices.columns,
    options: {
      update_existing: choices.updateExisting,
      default_country: country === "" ? null : country,
      tag_ids: choices.tagIds,
    },
  };
}

const ROW_PROBLEMS: Record<string, string> = {
  ROW_EMPTY: "The row is empty.",
  PHONE_MISSING: "No phone number.",
  PHONE_INVALID: "The phone number is not valid.",
  PHONE_NEEDS_COUNTRY: "The number has no country code. Set a default country or write it as +92…",
  PHONE_TOO_LONG: "The phone number is too long.",
  NAME_TOO_LONG: "The name is too long.",
  EMAIL_INVALID: "The email address is not valid.",
  OPT_IN_INVALID: "Opt-in must be yes, no, opted in, opted out, unknown or empty.",
  TAG_TOO_LONG: "A tag is longer than 64 characters.",
  TOO_MANY_TAGS: "More than 20 tags on one row.",
  CUSTOM_FIELD_INVALID: "A custom field value does not fit the field's type.",
  PHONES_ON_DIFFERENT_CONTACTS: "The numbers on this row belong to different contacts.",
  CONTACT_MERGED: "The matching contact was merged into another.",
  CONTACT_EXISTS: "A contact with this number exists and updating is turned off.",
  NO_CHANGES: "Nothing new to save.",
  ROW_CONFLICT: "Another change to the same contact happened at the same time.",
};

/** One sentence a person can act on for a row's error code. */
export function rowProblem(code: string | null | undefined): string {
  if (!code) return "";
  return ROW_PROBLEMS[code] ?? "This row couldn't be imported. Check its values and try again.";
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
