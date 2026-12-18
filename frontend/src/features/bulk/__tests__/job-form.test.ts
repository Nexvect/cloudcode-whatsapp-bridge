import { describe, expect, it } from "vitest";

import type { Job } from "@/features/bulk/api";
import {
  audienceProblems,
  detailsProblems,
  messageProblems,
  bodyPlaceholderCount,
  emptyForm,
  fillBody,
  formFromJob,
  formProblems,
  percent,
  runReason,
  splitIds,
  toDefinition,
} from "@/features/bulk/job-form";

const job = (definition: Job["definition"]): Job => ({
  id: "j1",
  name: "Eid sale",
  description: null,
  status: "draft",
  revision: 1,
  latest_version: 1,
  definition,
  cloned_from_job_id: null,
  last_run: null,
  archived_at: null,
  created_at: "2026-12-18T00:00:00Z",
  updated_at: "2026-12-18T00:00:00Z",
});

describe("job form", () => {
  it("starts with the safe consent policy", () => {
    const definition = toDefinition({ ...emptyForm(), phoneNumberId: "p", templateId: "t" });
    expect(definition.opt_in_policy).toBe("opted_in_only");
    expect(definition.audience).toEqual({
      all_contacts: true,
      tag_ids: [],
      contact_ids: [],
      exclude_tag_ids: [],
    });
  });

  it("round trips a saved job", () => {
    const definition: Job["definition"] = {
      schema_version: 1,
      phone_number_id: "p",
      template_id: "t",
      variables: [
        { source: "contact_name", fallback: "there" },
        { source: "custom_field", key: "city", fallback: null },
        { source: "text", value: "20%" },
      ],
      audience: { all_contacts: false, tag_ids: ["vip"], contact_ids: [], exclude_tag_ids: ["x"] },
      opt_in_policy: "allow_unknown",
    };
    const form = formFromJob(job(definition));
    expect(form.audienceMode).toBe("tags");
    expect(form.allowUnknownConsent).toBe(true);
    expect(toDefinition(form)).toEqual(definition);
  });

  it("only sends the ids of the chosen audience mode", () => {
    const form = { ...emptyForm(), audienceMode: "contacts" as const, tagIds: ["a"] };
    form.contactIds = "c1, c2\nc1\n\n c3";
    expect(toDefinition(form).audience).toMatchObject({
      all_contacts: false,
      tag_ids: [],
      contact_ids: ["c1", "c2", "c3"],
    });
    expect(splitIds("  ")).toEqual([]);
  });

  it("explains what is missing", () => {
    const problems = formProblems(
      { ...emptyForm(), variables: [{ source: "text", value: " ", key: "", fallback: "" }] },
      2,
    );
    expect(problems).toEqual([
      "Give the job a name.",
      "Pick the number to send from.",
      "Pick a template.",
      "The template has 2 variables, and the job fills 1.",
      "Variable 1 needs its text.",
    ]);
  });
});

describe("problems per step", () => {
  it("splits the form's problems by the step that can fix them", () => {
    const form = { ...emptyForm(), audienceMode: "tags" as const };
    expect(detailsProblems(form)).toEqual(["Give the job a name."]);
    expect(messageProblems(form, null)).toEqual([
      "Pick the number to send from.",
      "Pick a template.",
    ]);
    expect(audienceProblems(form)).toEqual(["Pick at least one tag."]);
    expect(formProblems(form, null)).toEqual([
      ...detailsProblems(form),
      ...messageProblems(form, null),
      ...audienceProblems(form),
    ]);
  });
});

describe("template helpers", () => {
  const body = "Hello {{1}}, your order {{2}} ships. Thanks {{1}}.";
  const components = [
    { type: "HEADER", text: "Hi {{9}}" },
    { type: "BODY", text: body },
  ];

  it("counts distinct body placeholders", () => {
    expect(bodyPlaceholderCount(components)).toBe(2);
    expect(bodyPlaceholderCount([{ type: "BODY", text: "No variables" }])).toBe(0);
    expect(bodyPlaceholderCount([])).toBeNull();
  });

  it("fills placeholders in order of first use", () => {
    expect(fillBody(body, ["Ali", "#42"])).toBe("Hello Ali, your order #42 ships. Thanks Ali.");
    expect(fillBody("Hi {{first_name}}", [])).toBe("Hi {{first_name}}");
  });
});

describe("run words", () => {
  it("explains pauses and holds", () => {
    expect(runReason("quality_dropped")).toContain("quality rating dropped");
    expect(runReason("held:number_paused")).toContain("paused");
    expect(runReason("held:something_new")).toBe("Waiting: sending is paused right now.");
    expect(runReason("template_disabled")).toContain("template");
    expect(runReason(null)).toBeNull();
  });

  it("never divides by zero", () => {
    expect(percent(0, 0)).toBe(0);
    expect(percent(1, 3)).toBe(33);
  });
});
