/**
 * Pure helpers for bulk jobs: the editor's form state, turning it into a job definition,
 * and the words shown for statuses and reasons. Kept free of React so they are easy to test.
 */
import type { Job, JobDefinition, RunStatus, Variable } from "@/features/bulk/api";

export type VariableSource = Variable["source"];

/** One template variable as the editor holds it: every field present, unused ones empty. */
export type VariableForm = { source: VariableSource; value: string; key: string; fallback: string };

export type AudienceMode = "all" | "tags" | "contacts";

export type JobForm = {
  name: string;
  description: string;
  phoneNumberId: string;
  templateId: string;
  variables: VariableForm[];
  audienceMode: AudienceMode;
  tagIds: string[];
  contactIds: string;
  excludeTagIds: string[];
  allowUnknownConsent: boolean;
};

export const emptyVariable = (): VariableForm => ({
  source: "contact_name",
  value: "",
  key: "",
  fallback: "",
});

export function emptyForm(): JobForm {
  return {
    name: "",
    description: "",
    phoneNumberId: "",
    templateId: "",
    variables: [],
    audienceMode: "all",
    tagIds: [],
    contactIds: "",
    excludeTagIds: [],
    allowUnknownConsent: false,
  };
}

export function formFromJob(job: Job): JobForm {
  const definition = job.definition;
  const audience = definition.audience;
  const contactIds = audience.contact_ids ?? [];
  const tagIds = audience.tag_ids ?? [];
  return {
    name: job.name,
    description: job.description ?? "",
    phoneNumberId: definition.phone_number_id,
    templateId: definition.template_id,
    variables: (definition.variables ?? []).map((variable) => {
      const { source } = variable;
      return {
        ...emptyVariable(),
        source,
        value: source === "text" ? variable.value : "",
        key: source === "custom_field" ? variable.key : "",
        fallback: source === "text" ? "" : (variable.fallback ?? ""),
      };
    }),
    audienceMode: audience.all_contacts ? "all" : contactIds.length ? "contacts" : "tags",
    tagIds,
    contactIds: contactIds.join("\n"),
    excludeTagIds: audience.exclude_tag_ids ?? [],
    allowUnknownConsent: definition.opt_in_policy === "allow_unknown",
  };
}

/** Split pasted ids on commas, spaces or new lines, dropping blanks and repeats. */
export function splitIds(text: string): string[] {
  return [...new Set(text.split(/[\s,]+/).filter(Boolean))];
}

function toVariable(variable: VariableForm): Variable {
  const fallback = variable.fallback.trim() || null;
  if (variable.source === "text") return { source: "text", value: variable.value };
  if (variable.source === "custom_field")
    return { source: "custom_field", key: variable.key, fallback };
  return { source: "contact_name", fallback };
}

export function toDefinition(form: JobForm): JobDefinition {
  return {
    schema_version: 1,
    phone_number_id: form.phoneNumberId,
    template_id: form.templateId,
    variables: form.variables.map(toVariable),
    audience: {
      all_contacts: form.audienceMode === "all",
      tag_ids: form.audienceMode === "tags" ? form.tagIds : [],
      contact_ids: form.audienceMode === "contacts" ? splitIds(form.contactIds) : [],
      exclude_tag_ids: form.excludeTagIds,
    },
    opt_in_policy: form.allowUnknownConsent ? "allow_unknown" : "opted_in_only",
  };
}

/** What still has to be filled in before the job can be saved, in words. */
/** Problems with the name. */
export function detailsProblems(form: JobForm): string[] {
  return form.name.trim() ? [] : ["Give the job a name."];
}

/** Problems with the number, template and variables. */
export function messageProblems(form: JobForm, placeholderCount: number | null): string[] {
  const problems: string[] = [];
  if (!form.phoneNumberId) problems.push("Pick the number to send from.");
  if (!form.templateId) problems.push("Pick a template.");
  if (placeholderCount !== null && form.variables.length !== placeholderCount) {
    problems.push(
      `The template has ${placeholderCount} variable${placeholderCount === 1 ? "" : "s"}, and the job fills ${form.variables.length}.`,
    );
  }
  form.variables.forEach((variable, index) => {
    if (variable.source === "text" && !variable.value.trim())
      problems.push(`Variable ${index + 1} needs its text.`);
    if (variable.source === "custom_field" && !variable.key)
      problems.push(`Variable ${index + 1} needs a field.`);
  });
  return problems;
}

/** Problems with who gets it. */
export function audienceProblems(form: JobForm): string[] {
  if (form.audienceMode === "tags" && form.tagIds.length === 0) return ["Pick at least one tag."];
  if (form.audienceMode === "contacts" && splitIds(form.contactIds).length === 0)
    return ["Paste at least one contact id."];
  return [];
}

export function formProblems(form: JobForm, placeholderCount: number | null): string[] {
  return [
    ...detailsProblems(form),
    ...messageProblems(form, placeholderCount),
    ...audienceProblems(form),
  ];
}

/** The number of {{n}} or {{name}} placeholders in a template's body, or null if unknown. */
export function bodyPlaceholderCount(components: Record<string, unknown>[] | undefined) {
  const body = components?.find(
    (component) => String(component.type ?? "").toUpperCase() === "BODY",
  );
  if (!body || typeof body.text !== "string") return null;
  return new Set(body.text.match(/\{\{\s*[\w.]+\s*\}\}/g) ?? []).size;
}

export function templateBody(components: Record<string, unknown>[] | undefined): string | null {
  const body = components?.find(
    (component) => String(component.type ?? "").toUpperCase() === "BODY",
  );
  return body && typeof body.text === "string" ? body.text : null;
}

/** The template body with each placeholder replaced, in order, by a sample value. */
export function fillBody(body: string, values: readonly string[]): string {
  const order: string[] = [];
  return body.replace(/\{\{\s*([\w.]+)\s*\}\}/g, (match, name: string) => {
    if (!order.includes(name)) order.push(name);
    return values[order.indexOf(name)] ?? match;
  });
}

/**
 * What each variable shows in the editor's live preview: fixed text as typed, anything taken
 * from the contact as a bracketed stand-in ("[Contact name]", "[city]"), since it differs per
 * person. An unfinished variable keeps its placeholder.
 */
export function previewValues(
  variables: readonly VariableForm[],
  fieldLabel: (key: string) => string | undefined = () => undefined,
): string[] {
  return variables.map((variable, index) => {
    if (variable.source === "text") return variable.value || `{{${index + 1}}}`;
    if (variable.source === "contact_name") return "[Contact name]";
    return variable.key ? `[${fieldLabel(variable.key) ?? variable.key}]` : `{{${index + 1}}}`;
  });
}

export const VARIABLE_SOURCES: Record<VariableSource, string> = {
  contact_name: "Contact name",
  custom_field: "Contact field",
  text: "Fixed text",
};

export const EXCLUSION_LABELS: Record<string, string> = {
  contact_unavailable: "Contact archived, merged or not found",
  excluded_tag: "Has an excluded tag",
  no_phone: "No phone number",
  suppressed: "On the do-not-message list",
  opted_out: "Asked not to be messaged",
  not_opted_in: "No recorded consent",
  invalid_number: "Number is not usable on WhatsApp",
  duplicate: "Same number as another contact",
  missing_variable: "A variable has no value",
  variable_too_long: "A variable is too long",
};

export const exclusionLabel = (reason: string | null | undefined) =>
  reason ? (EXCLUSION_LABELS[reason] ?? reason.replaceAll("_", " ")) : "";

export const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  preparing: "Preparing",
  queued: "Queued",
  running: "Sending",
  pause_requested: "Pausing",
  paused: "Paused",
  cancel_requested: "Cancelling",
  cancelled: "Cancelled",
  completed: "Completed",
  failed: "Failed",
};

export function runTone(status: RunStatus): "gray" | "green" | "amber" | "red" {
  if (status === "completed") return "green";
  if (status === "failed" || status === "cancelled") return "red";
  if (status === "paused" || status === "pause_requested" || status === "cancel_requested")
    return "amber";
  return "gray";
}

const REASONS: Record<string, string> = {
  quality_dropped: "Paused because the sending number's quality rating dropped.",
  template_changed: "Paused because the template changed in Meta. Start a new run instead.",
  sender_unavailable: "Paused because the sending number can no longer send.",
  sender_quality_low: "The sending number's quality is red.",
  nobody_eligible: "Nobody in the audience could be sent to.",
  too_many_recipients: "The audience is larger than one run may hold.",
  organization_inactive: "Paused because the organization is not active.",
  parameter_count_mismatch: "Paused because the template's variables no longer match the job.",
  "held:number_paused": "Waiting: sending from this number is paused.",
  "held:kill_switch": "Waiting: all outbound sending is paused.",
  "held:organization_paused": "Waiting: sending is paused for this organization.",
};

/** Why a run is in its state, in a sentence, or null when there is nothing to say. */
export function runReason(reason: string | null | undefined): string | null {
  if (!reason) return null;
  if (REASONS[reason]) return REASONS[reason];
  if (reason.startsWith("template_")) return "Paused because the template can no longer be sent.";
  if (reason.startsWith("held:")) return "Waiting: sending is paused right now.";
  return reason.replaceAll("_", " ");
}

/** A share of a total as a whole percent, safe for an empty run. */
export function percent(part: number, total: number): number {
  return total > 0 ? Math.round((part / total) * 100) : 0;
}
