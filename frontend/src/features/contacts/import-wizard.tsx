"use client";

import { useState, type FormEvent } from "react";

import { Button, FormError, Notice, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useCustomFields,
  useImportErrors,
  useImportJob,
  useImportMutations,
  useImports,
  useTags,
  type ImportJob,
  type ImportUploaded,
  type PreviewRow,
} from "@/features/contacts/api";
import {
  buildMapping,
  formatBytes,
  mappingProblems,
  rowProblem,
  targetOptions,
  type ImportChoices,
} from "@/features/contacts/mapping";
import { ContactsNav, EmptyState, formatDate } from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { ApiError } from "@/lib/api/client";

export function ImportWizard() {
  return (
    <RequirePermission permission="contacts.manage" what="contact imports">
      {(organizationId) => <Wizard organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Wizard({ organizationId }: { organizationId: string }) {
  const [uploaded, setUploaded] = useState<ImportUploaded | null>(null);
  const [watching, setWatching] = useState<string | null>(null);

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Contacts" />
      <ContactsNav current="/contacts/import/" />
      {watching ? (
        <Progress
          organizationId={organizationId}
          importId={watching}
          onDone={() => {
            setWatching(null);
            setUploaded(null);
          }}
        />
      ) : uploaded ? (
        <MapColumns
          organizationId={organizationId}
          job={uploaded}
          onStarted={() => setWatching(uploaded.id)}
          onCancelled={() => setUploaded(null)}
        />
      ) : (
        <Upload organizationId={organizationId} onUploaded={setUploaded} />
      )}
      <RecentImports organizationId={organizationId} onOpen={setWatching} />
    </div>
  );
}

function Upload({
  organizationId,
  onUploaded,
}: {
  organizationId: string;
  onUploaded: (job: ImportUploaded) => void;
}) {
  const { upload } = useImportMutations(organizationId);
  const [file, setFile] = useState<File | null>(null);
  const duplicate =
    upload.error instanceof ApiError && upload.error.code === "IMPORT_DUPLICATE_FILE";

  const send = (allowDuplicate: boolean) => {
    if (file) upload.mutate({ file, allowDuplicate }, { onSuccess: onUploaded });
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    send(false);
  };

  return (
    <section aria-label="Upload a CSV file" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">1. Upload a CSV file</h2>
      <p className="text-fg-muted text-sm">
        The first line must name the columns. One column must hold phone numbers. UTF-8, up to 10 MB
        and 50,000 rows. Nothing is imported until you check the preview and start.
      </p>
      <form onSubmit={onSubmit} className="flex items-end gap-3">
        <div>
          <label htmlFor="csv-file" className="block text-sm font-medium">
            CSV file
          </label>
          <input
            id="csv-file"
            type="file"
            accept=".csv,text/csv"
            className="mt-1 text-sm"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        </div>
        <Button type="submit" disabled={!file} busy={upload.isPending}>
          Upload
        </Button>
      </form>
      <FormError error={upload.error} />
      {duplicate ? (
        <Button variant="secondary" onClick={() => send(true)}>
          Upload it again anyway
        </Button>
      ) : null}
    </section>
  );
}

function MapColumns({
  organizationId,
  job,
  onStarted,
  onCancelled,
}: {
  organizationId: string;
  job: ImportUploaded;
  onStarted: () => void;
  onCancelled: () => void;
}) {
  const fields = useCustomFields(organizationId);
  const tags = useTags(organizationId);
  const { preview, start, cancel } = useImportMutations(organizationId);
  const [choices, setChoices] = useState<ImportChoices>({
    columns: Object.fromEntries(
      job.headers.map((header) => [header, job.suggested_mapping[header] ?? "ignore"]),
    ),
    updateExisting: true,
    defaultCountry: "",
    tagIds: [],
  });
  const problems = mappingProblems(choices.columns);
  const options = targetOptions(fields.data ?? []);
  const mapping = buildMapping(choices);

  const setColumn = (header: string, target: string) => {
    setChoices({ ...choices, columns: { ...choices.columns, [header]: target } });
    preview.reset();
  };

  return (
    <section aria-label="Map columns" className="border-line space-y-4 rounded border p-4">
      <h2 className="font-medium">2. Choose where each column goes</h2>
      <p className="text-fg-muted text-sm">
        {job.filename} · {formatBytes(job.size_bytes)} · {job.total_rows} rows
      </p>
      <div className="grid grid-cols-2 gap-3">
        {job.headers.map((header) => (
          <SelectField
            key={header}
            label={header}
            value={choices.columns[header]}
            onChange={(event) => setColumn(header, event.target.value)}
          >
            {options.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </SelectField>
        ))}
      </div>

      <div className="flex flex-wrap items-end gap-4">
        <TextField
          label="Default country"
          placeholder="PK"
          maxLength={2}
          hint="For numbers written without +country code, like 0300 1234567."
          value={choices.defaultCountry}
          onChange={(event) => setChoices({ ...choices, defaultCountry: event.target.value })}
        />
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={choices.updateExisting}
            onChange={(event) => setChoices({ ...choices, updateExisting: event.target.checked })}
          />
          Update contacts that already exist (empty cells never erase data)
        </label>
      </div>
      {tags.data && tags.data.length > 0 ? (
        <fieldset className="text-sm">
          <legend className="font-medium">Add these tags to every imported contact</legend>
          <div className="mt-1 flex flex-wrap gap-3">
            {tags.data.map((tag) => (
              <label key={tag.id} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={choices.tagIds.includes(tag.id)}
                  onChange={(event) =>
                    setChoices({
                      ...choices,
                      tagIds: event.target.checked
                        ? [...choices.tagIds, tag.id]
                        : choices.tagIds.filter((id) => id !== tag.id),
                    })
                  }
                />
                {tag.name}
              </label>
            ))}
          </div>
        </fieldset>
      ) : null}

      {problems.length > 0 ? (
        <ul role="alert" className="bg-warning-subtle text-warning-fg rounded px-3 py-2 text-sm">
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}

      <div className="flex gap-2">
        <Button
          variant="secondary"
          disabled={problems.length > 0}
          busy={preview.isPending}
          onClick={() => preview.mutate({ importId: job.id, mapping })}
        >
          Preview
        </Button>
        <Button
          disabled={problems.length > 0 || !preview.isSuccess}
          busy={start.isPending}
          onClick={() => start.mutate({ importId: job.id, mapping }, { onSuccess: onStarted })}
        >
          Start import
        </Button>
        <Button
          variant="danger"
          busy={cancel.isPending}
          onClick={() => cancel.mutate(job.id, { onSuccess: onCancelled })}
        >
          Cancel
        </Button>
      </div>
      <FormError error={preview.error ?? start.error ?? cancel.error} />
      {preview.data ? <PreviewTable rows={preview.data.rows} /> : null}
    </section>
  );
}

const OUTCOME_LABELS: Record<PreviewRow["outcome"], string> = {
  created: "New contact",
  updated: "Updates a contact",
  skipped: "Skipped",
  failed: "Fails",
};

export function PreviewTable({ rows }: { rows: PreviewRow[] }) {
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">The first {rows.length} rows would do this:</h3>
      <table className="w-full text-left text-sm">
        <thead className="border-line text-fg-muted border-b">
          <tr>
            <th className="py-1 font-medium">Row</th>
            <th className="py-1 font-medium">Result</th>
            <th className="py-1 font-medium">Details</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.row_number} className="border-line-subtle border-b align-top">
              <td className="py-1">{row.row_number}</td>
              <td className="py-1">{OUTCOME_LABELS[row.outcome]}</td>
              <td className="py-1">
                {row.error_code
                  ? `${rowProblem(row.error_code)}${row.column ? ` (column "${row.column}")` : ""}`
                  : Object.entries(row.values)
                      .map(([key, value]) => `${key}: ${value}`)
                      .join(" · ")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const STATE_LABELS: Record<ImportJob["state"], string> = {
  uploaded: "Not started",
  queued: "Waiting",
  running: "Importing",
  completed: "Finished",
  failed: "Failed",
  cancelled: "Cancelled",
};

function Progress({
  organizationId,
  importId,
  onDone,
}: {
  organizationId: string;
  importId: string;
  onDone: () => void;
}) {
  const job = useImportJob(organizationId, importId);
  const { cancel } = useImportMutations(organizationId);
  if (job.isPending) return <Loading />;
  if (job.isError) return <QueryError query={job} what="this import" />;
  const data = job.data;
  const running = data.state === "queued" || data.state === "running";
  const finished = !running && data.state !== "uploaded";

  return (
    <section aria-label="Import progress" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">
        3. {data.filename}: {STATE_LABELS[data.state]}
      </h2>
      <progress
        className="w-full"
        max={Math.max(data.total_rows, 1)}
        value={data.processed_rows}
        aria-label="Rows processed"
      />
      <p className="text-sm">
        {data.processed_rows} of {data.total_rows} rows · {data.created_count} new ·{" "}
        {data.updated_count} updated · {data.skipped_count} skipped · {data.failed_count} failed
      </p>
      {data.state === "failed" ? (
        <p role="alert" className="bg-danger-subtle text-danger-fg rounded px-3 py-2 text-sm">
          The import stopped ({data.error_code ?? "unknown error"}). Rows already done are kept.
        </p>
      ) : null}
      {data.state === "completed" ? <Notice>Import finished.</Notice> : null}
      <div className="flex gap-2">
        {running ? (
          <Button variant="danger" busy={cancel.isPending} onClick={() => cancel.mutate(importId)}>
            Stop import
          </Button>
        ) : null}
        {finished ? (
          <Button variant="secondary" onClick={onDone}>
            Import another file
          </Button>
        ) : null}
      </div>
      <FormError error={cancel.error} />
      {finished && data.failed_count + data.skipped_count > 0 ? (
        <RowErrors organizationId={organizationId} importId={importId} />
      ) : null}
    </section>
  );
}

function RowErrors({ organizationId, importId }: { organizationId: string; importId: string }) {
  const errors = useImportErrors(organizationId, importId, true);
  if (errors.isPending) return <Loading />;
  if (errors.isError) return <QueryError query={errors} what="the error report" />;
  return (
    <div className="space-y-1">
      <h3 className="text-sm font-medium">Rows that were not imported</h3>
      <ul className="text-sm">
        {errors.data.items.map((error) => (
          <li key={error.id}>
            Row {error.row_number}: {rowProblem(error.error_code)}
            {error.column ? ` (column "${error.column}")` : ""}
          </li>
        ))}
      </ul>
      {errors.data.next_cursor ? (
        <p className="text-fg-muted text-xs">Only the first 100 are shown.</p>
      ) : null}
    </div>
  );
}

function RecentImports({
  organizationId,
  onOpen,
}: {
  organizationId: string;
  onOpen: (importId: string) => void;
}) {
  const imports = useImports(organizationId);
  if (imports.isPending) return null;
  if (imports.isError) return <QueryError query={imports} what="imports" />;
  return (
    <section aria-label="Recent imports" className="space-y-2">
      <h2 className="font-medium">Recent imports</h2>
      {imports.data.items.length === 0 ? (
        <EmptyState>No imports yet.</EmptyState>
      ) : (
        <ul className="divide-line-subtle divide-y text-sm">
          {imports.data.items.map((job) => (
            <li key={job.id} className="flex items-center justify-between py-2">
              <span>
                {job.filename} · {formatDate(job.created_at)} · {STATE_LABELS[job.state]} ·{" "}
                {job.created_count} new, {job.updated_count} updated, {job.failed_count} failed
              </span>
              {job.state !== "uploaded" ? (
                <Button variant="secondary" onClick={() => onOpen(job.id)}>
                  Details
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
