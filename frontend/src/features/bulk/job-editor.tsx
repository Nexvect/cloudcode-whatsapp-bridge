"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { buttonClasses } from "@/components/ui/button";
import { SectionCard } from "@/components/ui/card";
import { Button, ErrorSummary, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { Stepper } from "@/components/ui/stepper";
import { Checkbox, MultiPick } from "@/features/automation/shared";
import {
  useJob,
  useJobMutations,
  useJobVersions,
  usePreview,
  type Job,
  type Preview,
} from "@/features/bulk/api";
import {
  audienceProblems,
  bodyPlaceholderCount,
  detailsProblems,
  emptyForm,
  emptyVariable,
  exclusionLabel,
  fillBody,
  previewValues,
  formFromJob,
  formProblems,
  messageProblems,
  splitIds,
  templateBody,
  toDefinition,
  VARIABLE_SOURCES,
  type AudienceMode,
  type JobForm,
  type VariableForm,
  type VariableSource,
} from "@/features/bulk/job-form";
import { formatTime, MessagePreview, useSenders } from "@/features/bulk/shared";
import { useCustomFields, useTags } from "@/features/contacts/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useTemplates } from "@/features/whatsapp/api";
import { useUnsavedChanges } from "@/lib/forms/use-unsaved-changes";

const sameForm = (a: JobForm, b: JobForm) => JSON.stringify(a) === JSON.stringify(b);

export function JobEditor({ jobId }: { jobId: string | null }) {
  return (
    <RequirePermission permission="bulk.manage" what="bulk messaging">
      {(organizationId) => <Editor organizationId={organizationId} jobId={jobId} />}
    </RequirePermission>
  );
}

function Editor({ organizationId, jobId }: { organizationId: string; jobId: string | null }) {
  const job = useJob(organizationId, jobId);
  if (jobId && job.isPending) return <Loading shape="form" rows={4} />;
  if (jobId && job.error) return <QueryError query={job} what="this job" />;
  return <EditorForm organizationId={organizationId} job={job.data ?? null} />;
}

const STEPS = ["Details", "Message", "Audience", "Review"];

function EditorForm({ organizationId, job }: { organizationId: string; job: Job | null }) {
  const router = useRouter();
  const [initial] = useState<JobForm>(() => (job ? formFromJob(job) : emptyForm()));
  const [form, setForm] = useState<JobForm>(initial);
  const [showProblems, setShowProblems] = useState(false);
  // Bumped whenever the problem list should take focus (a blocked Next or Save).
  const [problemFocus, setProblemFocus] = useState(0);
  const [step, setStep] = useState(0);
  // An existing job is complete, so every step is open from the start.
  const [reached, setReached] = useState(job ? STEPS.length - 1 : 0);
  const senders = useSenders(organizationId);
  const templates = useTemplates(organizationId);
  const tags = useTags(organizationId);
  const fields = useCustomFields(organizationId);
  const versions = useJobVersions(organizationId, job?.id ?? null);
  const preview = usePreview(organizationId);
  const { create, update } = useJobMutations(organizationId);
  const saving = create.isPending || update.isPending;
  useUnsavedChanges(!saving && !create.isSuccess && !update.isSuccess && !sameForm(form, initial));

  const sender = senders.find((s) => s.id === form.phoneNumberId);
  const choices = (templates.data ?? []).filter(
    (template) =>
      !template.removed_at &&
      (!sender || template.messaging_account_id === sender.messagingAccountId),
  );
  const template = (templates.data ?? []).find((t) => t.id === form.templateId);
  const placeholders = template ? bodyPlaceholderCount(template.components) : null;
  const body = template ? templateBody(template.components) : null;
  const problems = formProblems(form, placeholders);

  const set = (changes: Partial<JobForm>) => {
    preview.reset();
    setForm((current) => ({ ...current, ...changes }));
  };
  const pickTemplate = (templateId: string) => {
    const picked = (templates.data ?? []).find((t) => t.id === templateId);
    const count = picked ? bodyPlaceholderCount(picked.components) : null;
    const variables =
      count === null
        ? form.variables
        : Array.from({ length: count }, (_, i) => form.variables[i] ?? emptyVariable());
    set({ templateId, variables });
  };
  const setVariable = (index: number, changes: Partial<VariableForm>) =>
    set({
      variables: form.variables.map((variable, i) =>
        i === index ? { ...variable, ...changes } : variable,
      ),
    });

  const stepProblems = (index: number) =>
    index === 0
      ? detailsProblems(form)
      : index === 1
        ? messageProblems(form, placeholders)
        : index === 2
          ? audienceProblems(form)
          : problems;

  const goTo = (index: number) => {
    setShowProblems(false);
    setStep(index);
    setReached((furthest) => Math.max(furthest, index));
    if (index === STEPS.length - 1 && problems.length === 0) preview.mutate(toDefinition(form));
  };
  const next = () => {
    if (stepProblems(step).length) {
      setShowProblems(true);
      setProblemFocus((key) => key + 1);
      return;
    }
    goTo(step + 1);
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    if (step < STEPS.length - 1) {
      next();
      return;
    }
    if (problems.length) {
      // Send people to the first step that still needs something.
      const first = [0, 1, 2].find((index) => stepProblems(index).length > 0) ?? 0;
      setStep(first);
      setShowProblems(true);
      setProblemFocus((key) => key + 1);
      return;
    }
    const definition = toDefinition(form);
    const done = () => router.push("/bulk-messaging/");
    if (job) {
      update.mutate(
        {
          jobId: job.id,
          body: {
            revision: job.revision,
            name: form.name.trim(),
            description: form.description.trim() || null,
            definition,
          },
        },
        { onSuccess: done },
      );
    } else {
      create.mutate(
        { name: form.name.trim(), description: form.description.trim() || null, definition },
        { onSuccess: done },
      );
    }
  };

  const tagOptions = (tags.data ?? []).map((tag) => ({ id: tag.id, label: tag.name }));
  const fieldOptions = (fields.data ?? []).filter((field) => !field.archived_at);
  const shown = showProblems ? stepProblems(step) : [];
  const tagNames = (ids: string[]) =>
    ids.map((id) => tagOptions.find((tag) => tag.id === id)?.label ?? id).join(", ");
  const audienceSummary =
    form.audienceMode === "all"
      ? "All contacts"
      : form.audienceMode === "tags"
        ? `Contacts tagged ${tagNames(form.tagIds) || "(none picked)"}`
        : `${splitIds(form.contactIds).length} specific contacts`;
  const filledBody = body
    ? fillBody(
        body,
        previewValues(
          form.variables,
          (key) => fieldOptions.find((field) => field.key === key)?.label,
        ),
      )
    : null;

  return (
    <form onSubmit={save} className="max-w-3xl space-y-6" noValidate>
      <PageHeader
        title={job ? `Edit ${job.name}` : "New bulk job"}
        description={
          job
            ? `Saving a change makes version ${job.latest_version + 1}. Past runs keep the version they used.`
            : undefined
        }
      >
        <Link href="/bulk-messaging/" className={buttonClasses({ variant: "ghost" })}>
          Back to jobs
        </Link>
      </PageHeader>

      <Stepper label="Job steps" steps={STEPS} current={step} reachable={reached} onSelect={goTo} />
      <ErrorSummary
        problems={shown}
        focusKey={problemFocus}
        title={`Fix these to ${step < STEPS.length - 1 ? "go on" : "save the job"}`}
      />

      {step === 0 ? (
        <SectionCard title="Details" description="A name your team will recognise in the job list.">
          <div className="space-y-3">
            <TextField
              label="Name"
              value={form.name}
              maxLength={200}
              onChange={(event) => set({ name: event.target.value })}
            />
            <TextField
              label="Description (optional)"
              value={form.description}
              maxLength={2000}
              onChange={(event) => set({ description: event.target.value })}
            />
          </div>
        </SectionCard>
      ) : null}

      {step === 1 ? (
        <SectionCard
          title="Message"
          description="Bulk messages must use an approved template from the number you send from."
        >
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <SelectField
                label="Send from"
                value={form.phoneNumberId}
                onChange={(event) => set({ phoneNumberId: event.target.value, templateId: "" })}
              >
                <option value="">Choose a number</option>
                {senders.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                    {s.quality ? `, quality ${s.quality.toLowerCase()}` : ""}
                    {s.paused ? ", sending paused" : ""}
                  </option>
                ))}
              </SelectField>
              <SelectField
                label="Template"
                value={form.templateId}
                disabled={!form.phoneNumberId}
                onChange={(event) => pickTemplate(event.target.value)}
              >
                <option value="">Choose an approved template</option>
                {choices.map((t) => (
                  <option key={t.id} value={t.id} disabled={!t.is_sendable}>
                    {t.name} ({t.language}, {(t.category ?? "").toLowerCase()})
                    {t.is_sendable ? "" : `, ${(t.status ?? "").toLowerCase()}`}
                  </option>
                ))}
              </SelectField>
            </div>
            {filledBody ? <MessagePreview text={filledBody} /> : null}

            {form.variables.map((variable, index) => (
              <fieldset
                key={index}
                className="border-line grid gap-3 rounded-lg border p-3 sm:grid-cols-3"
              >
                <legend className="px-1 text-sm font-medium">Variable {index + 1}</legend>
                <SelectField
                  label="Filled with"
                  value={variable.source}
                  onChange={(event) =>
                    setVariable(index, { source: event.target.value as VariableSource })
                  }
                >
                  {Object.entries(VARIABLE_SOURCES).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </SelectField>
                {variable.source === "text" ? (
                  <TextField
                    label="Text"
                    className="sm:col-span-2"
                    value={variable.value}
                    maxLength={1024}
                    onChange={(event) => setVariable(index, { value: event.target.value })}
                  />
                ) : (
                  <>
                    {variable.source === "custom_field" ? (
                      <SelectField
                        label="Field"
                        value={variable.key}
                        onChange={(event) => setVariable(index, { key: event.target.value })}
                      >
                        <option value="">Choose a field</option>
                        {fieldOptions.map((field) => (
                          <option key={field.id} value={field.key}>
                            {field.label}
                          </option>
                        ))}
                      </SelectField>
                    ) : null}
                    <TextField
                      label="If empty, use"
                      value={variable.fallback}
                      maxLength={1024}
                      onChange={(event) => setVariable(index, { fallback: event.target.value })}
                      hint="Leave empty to skip contacts without a value."
                    />
                  </>
                )}
              </fieldset>
            ))}
          </div>
        </SectionCard>
      ) : null}

      {step === 2 ? (
        <SectionCard
          title="Audience"
          description="Contacts who opted out never get bulk messages, whatever you pick here."
        >
          <div className="space-y-4">
            <SelectField
              label="Who to send to"
              value={form.audienceMode}
              onChange={(event) => set({ audienceMode: event.target.value as AudienceMode })}
            >
              <option value="all">All contacts</option>
              <option value="tags">Contacts with any of these tags</option>
              <option value="contacts">Specific contacts</option>
            </SelectField>
            {form.audienceMode === "tags" ? (
              <MultiPick
                legend="Tags"
                options={tagOptions}
                selected={form.tagIds}
                onChange={(tagIds) => set({ tagIds })}
                empty="No tags yet. Add tags on the Contacts page."
              />
            ) : null}
            {form.audienceMode === "contacts" ? (
              <label className="block text-sm font-medium">
                Contact ids, one per line (up to 1000)
                <textarea
                  className="border-line-strong bg-surface mt-1 h-28 w-full rounded-md border px-3 py-2 font-mono text-xs"
                  value={form.contactIds}
                  onChange={(event) => set({ contactIds: event.target.value })}
                />
              </label>
            ) : null}
            <MultiPick
              legend="Leave out contacts with these tags"
              options={tagOptions}
              selected={form.excludeTagIds}
              onChange={(excludeTagIds) => set({ excludeTagIds })}
              empty="No tags yet."
            />
            <Checkbox
              label="Also send to contacts whose consent is unknown (never to anyone who opted out)"
              checked={form.allowUnknownConsent}
              onChange={(allowUnknownConsent) => set({ allowUnknownConsent })}
            />
          </div>
        </SectionCard>
      ) : null}

      {step === 3 ? (
        <SectionCard
          title="Review"
          description="Saving keeps the job as a draft. You start a run from the job list."
          actions={
            <Button
              variant="secondary"
              size="sm"
              busy={preview.isPending}
              disabled={problems.length > 0}
              onClick={() => preview.mutate(toDefinition(form))}
            >
              Check again
            </Button>
          }
        >
          <div className="space-y-4">
            <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[max-content_1fr]">
              <dt className="text-fg-muted">Name</dt>
              <dd>{form.name.trim() || "—"}</dd>
              <dt className="text-fg-muted">Send from</dt>
              <dd>{sender?.label ?? "—"}</dd>
              <dt className="text-fg-muted">Template</dt>
              <dd>{template ? `${template.name} (${template.language})` : "—"}</dd>
              <dt className="text-fg-muted">Audience</dt>
              <dd>
                {audienceSummary}
                {form.excludeTagIds.length ? `, leaving out ${tagNames(form.excludeTagIds)}` : ""}
                {form.allowUnknownConsent ? ", including unknown consent" : ""}
              </dd>
            </dl>
            {filledBody ? <MessagePreview text={filledBody} /> : null}
            {preview.isPending ? (
              <p role="status" className="text-fg-muted text-sm">
                Checking who gets it…
              </p>
            ) : null}
            {preview.data ? <PreviewPanel result={preview.data} body={body} /> : null}
          </div>
        </SectionCard>
      ) : null}

      <FormError error={preview.error ?? create.error ?? update.error} />

      <div className="flex flex-wrap justify-between gap-2">
        {step > 0 ? (
          <Button variant="secondary" onClick={() => goTo(step - 1)}>
            Back
          </Button>
        ) : (
          <span />
        )}
        {step < STEPS.length - 1 ? (
          <Button type="submit">Next: {STEPS[step + 1]}</Button>
        ) : (
          <Button type="submit" busy={saving}>
            {job ? "Save changes" : "Save as draft"}
          </Button>
        )}
      </div>

      {versions.data && versions.data.length > 1 ? (
        <SectionCard title="Versions">
          <ul className="text-fg-muted space-y-1 text-sm">
            {versions.data.map((version) => (
              <li key={version.id}>
                Version {version.number}, saved {formatTime(version.created_at)}
              </li>
            ))}
          </ul>
        </SectionCard>
      ) : null}
    </form>
  );
}

function PreviewPanel({ result, body }: { result: Preview; body: string | null }) {
  const excluded = Object.entries(result.excluded);
  return (
    <section aria-label="Audience check" className="border-line space-y-3 rounded-lg border p-4">
      <p className="font-medium">
        {result.eligible} of {result.total} contacts would get this message right now.
      </p>
      {result.template_problem ? (
        <p role="alert" className="text-danger-fg text-sm">
          The template cannot be sent: {result.template_problem.replaceAll("_", " ")}.
        </p>
      ) : null}
      {result.too_many ? (
        <p role="alert" className="text-danger-fg text-sm">
          More than {result.max_recipients} contacts match, which is more than one run may hold.
        </p>
      ) : null}
      {excluded.length ? (
        <ul className="text-fg-secondary list-inside list-disc text-sm">
          {excluded.map(([reason, count]) => (
            <li key={reason}>
              {count} left out: {exclusionLabel(reason)}
            </li>
          ))}
        </ul>
      ) : null}
      {result.sample.length ? (
        <div className="space-y-2 text-sm">
          <p className="font-medium">How it reads for the first few</p>
          <ul className="space-y-2">
            {result.sample.slice(0, 5).map((recipient) => (
              <li key={recipient.contact_id} className="bg-subtle rounded p-2">
                <span className="text-fg-muted">
                  {recipient.display_name ?? "No name"}, {recipient.e164}:
                </span>{" "}
                {body
                  ? fillBody(body, recipient.body_parameters)
                  : recipient.body_parameters.join(", ")}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
