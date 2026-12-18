"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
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
  bodyPlaceholderCount,
  emptyForm,
  emptyVariable,
  exclusionLabel,
  fillBody,
  previewValues,
  formFromJob,
  formProblems,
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

export function JobEditor({ jobId }: { jobId: string | null }) {
  return (
    <RequirePermission permission="bulk.manage" what="bulk messaging">
      {(organizationId) => <Editor organizationId={organizationId} jobId={jobId} />}
    </RequirePermission>
  );
}

function Editor({ organizationId, jobId }: { organizationId: string; jobId: string | null }) {
  const job = useJob(organizationId, jobId);
  if (jobId && job.isPending) return <Loading />;
  if (jobId && job.error) return <QueryError query={job} what="this job" />;
  return <EditorForm organizationId={organizationId} job={job.data ?? null} />;
}

function EditorForm({ organizationId, job }: { organizationId: string; job: Job | null }) {
  const router = useRouter();
  const [form, setForm] = useState<JobForm>(() => (job ? formFromJob(job) : emptyForm()));
  const [showProblems, setShowProblems] = useState(false);
  const senders = useSenders(organizationId);
  const templates = useTemplates(organizationId);
  const tags = useTags(organizationId);
  const fields = useCustomFields(organizationId);
  const versions = useJobVersions(organizationId, job?.id ?? null);
  const preview = usePreview(organizationId);
  const { create, update } = useJobMutations(organizationId);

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

  const check = () => {
    setShowProblems(true);
    if (problems.length === 0) preview.mutate(toDefinition(form));
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    setShowProblems(true);
    if (problems.length) return;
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

  return (
    <form onSubmit={save} className="max-w-3xl space-y-6">
      <PageHeader title={job ? `Edit ${job.name}` : "New bulk job"}>
        <Link href="/bulk-messaging/" className="text-sm underline">
          Back to jobs
        </Link>
      </PageHeader>
      {job ? (
        <p className="text-fg-muted text-sm">
          Saving a change makes version {job.latest_version + 1}. Past runs keep the version they
          used.
        </p>
      ) : null}

      <section className="space-y-3">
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
      </section>

      <section className="space-y-3">
        <h2 className="font-medium">Message</h2>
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
        {body ? (
          <MessagePreview
            text={fillBody(
              body,
              previewValues(
                form.variables,
                (key) => fieldOptions.find((field) => field.key === key)?.label,
              ),
            )}
          />
        ) : null}

        {form.variables.map((variable, index) => (
          <fieldset
            key={index}
            className="border-line grid gap-3 rounded border p-3 sm:grid-cols-3"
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
      </section>

      <section className="space-y-3">
        <h2 className="font-medium">Audience</h2>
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
              className="border-line-strong mt-1 h-28 w-full rounded border px-3 py-2 font-mono text-xs"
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
      </section>

      {showProblems && problems.length ? (
        <ul
          role="alert"
          className="bg-warning-subtle text-warning-fg list-inside list-disc rounded p-3 text-sm"
        >
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}

      {preview.data ? <PreviewPanel result={preview.data} body={body} /> : null}
      <FormError error={preview.error ?? create.error ?? update.error} />

      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" busy={preview.isPending} onClick={check}>
          Check who gets it
        </Button>
        <Button type="submit" busy={create.isPending || update.isPending}>
          {job ? "Save changes" : "Save as draft"}
        </Button>
      </div>

      {versions.data && versions.data.length > 1 ? (
        <section className="space-y-1 text-sm">
          <h2 className="font-medium">Versions</h2>
          <ul className="text-fg-muted">
            {versions.data.map((version) => (
              <li key={version.id}>
                Version {version.number}, saved {formatTime(version.created_at)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </form>
  );
}

function PreviewPanel({ result, body }: { result: Preview; body: string | null }) {
  const excluded = Object.entries(result.excluded);
  return (
    <section aria-label="Audience check" className="border-line space-y-3 rounded border p-4">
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
