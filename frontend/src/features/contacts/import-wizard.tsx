"use client";

import { Download } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge, type BadgeTone } from "@/components/ui/badge";
import { cn } from "@/components/ui/cn";
import { Field } from "@/components/ui/field";
import {
  Button,
  ErrorSummary,
  FormError,
  Notice,
  SelectField,
  TextField,
} from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { Stepper } from "@/components/ui/stepper";
import { Table, TD, TH, THead, TR } from "@/components/ui/table";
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
import { downloadCsv } from "@/lib/csv";
import { RequirePermission } from "@/features/settings/require-permission";
import { ApiError } from "@/lib/api/client";
import { required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { useConfirm } from "@/components/ui/confirm";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

export function ImportWizard() {
  return (
    <RequirePermission permission="contacts.manage" what="contact imports">
      {(organizationId) => <Wizard organizationId={organizationId} />}
    </RequirePermission>
  );
}

const STEPS = ["Upload", "Match columns", "Review", "Import"];

type Stage =
  | { step: "upload" }
  | { step: "map"; job: ImportUploaded; choices?: ImportChoices }
  | { step: "review"; job: ImportUploaded; choices: ImportChoices; rows: PreviewRow[] }
  | { step: "import"; importId: string };

const STEP_INDEX: Record<Stage["step"], number> = { upload: 0, map: 1, review: 2, import: 3 };

function Wizard({ organizationId }: { organizationId: string }) {
  const [stage, setStage] = useState<Stage>({ step: "upload" });
  const restart = () => setStage({ step: "upload" });

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Contacts" />
      <ContactsNav current="/contacts/import/" />
      <Stepper label="Import steps" steps={STEPS} current={STEP_INDEX[stage.step]} />
      {stage.step === "upload" ? (
        <Upload
          organizationId={organizationId}
          onUploaded={(job) => setStage({ step: "map", job })}
        />
      ) : stage.step === "map" ? (
        <MapColumns
          organizationId={organizationId}
          job={stage.job}
          initial={stage.choices}
          onPreviewed={(choices, rows) =>
            setStage({ step: "review", job: stage.job, choices, rows })
          }
          onCancelled={restart}
        />
      ) : stage.step === "review" ? (
        <Review
          organizationId={organizationId}
          job={stage.job}
          choices={stage.choices}
          rows={stage.rows}
          onBack={() => setStage({ step: "map", job: stage.job, choices: stage.choices })}
          onStarted={() => setStage({ step: "import", importId: stage.job.id })}
          onCancelled={restart}
        />
      ) : (
        <Progress organizationId={organizationId} importId={stage.importId} onDone={restart} />
      )}
      <RecentImports
        organizationId={organizationId}
        onOpen={(importId) => setStage({ step: "import", importId })}
      />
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

  const v = useFormValidation({
    fields: {
      file: {
        label: "CSV file",
        value: file?.name ?? "",
        rules: [
          required("Choose the CSV file to upload."),
          () =>
            file && !/\.csv$/i.test(file.name) && file.type !== "text/csv"
              ? "Choose a .csv file. In Excel or Google Sheets, use Save as or Download as CSV."
              : null,
          () =>
            file && file.size > MAX_UPLOAD_BYTES
              ? "This file is over 10 MB. Split it into smaller files and import each one."
              : null,
        ],
      },
    },
    serverError: duplicate ? null : upload.error,
  });

  // The file is the field's value, so check it as soon as one is picked.
  const { touch } = v;
  useEffect(() => {
    if (file) touch("file");
  }, [file, touch]);

  const send = (allowDuplicate: boolean) => {
    if (file) upload.mutate({ file, allowDuplicate }, { onSuccess: onUploaded });
  };

  const onSubmit = v.handleSubmit(() => send(false));

  return (
    <section aria-label="Upload a CSV file" className={STEP_CARD}>
      <h2 className="text-fg text-base font-semibold">Upload a CSV file</h2>
      <p className="text-fg-muted text-sm">
        The first line must name the columns. One column must hold phone numbers. UTF-8, up to 10 MB
        and 50,000 rows. Nothing is imported until you check the preview and start.
      </p>
      <form {...v.formProps} onSubmit={onSubmit} className="space-y-3">
        <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
        <Field label="CSV file" id={v.idFor("file")} error={v.error("file")}>
          {(control) => (
            <input
              {...control}
              type="file"
              accept=".csv,text/csv"
              className="text-fg-secondary file:border-line-strong file:bg-surface file:text-fg hover:file:bg-subtle block text-sm file:mr-3 file:rounded-md file:border file:px-3 file:py-1.5 file:text-sm file:font-medium"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
          )}
        </Field>
        <FormError error={duplicate ? upload.error : v.otherError} />
        <Button type="submit" busy={upload.isPending}>
          Upload
        </Button>
      </form>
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
  initial,
  onPreviewed,
  onCancelled,
}: {
  organizationId: string;
  job: ImportUploaded;
  initial?: ImportChoices;
  onPreviewed: (choices: ImportChoices, rows: PreviewRow[]) => void;
  onCancelled: () => void;
}) {
  const fields = useCustomFields(organizationId);
  const tags = useTags(organizationId);
  const { preview, cancel } = useImportMutations(organizationId);
  const [choices, setChoices] = useState<ImportChoices>(
    () =>
      initial ?? {
        columns: Object.fromEntries(
          job.headers.map((header) => [header, job.suggested_mapping[header] ?? "ignore"]),
        ),
        updateExisting: true,
        defaultCountry: "",
        tagIds: [],
      },
  );
  const problems = mappingProblems(choices.columns);
  const options = targetOptions(fields.data ?? []);
  const mapping = buildMapping(choices);

  const setColumn = (header: string, target: string) => {
    setChoices({ ...choices, columns: { ...choices.columns, [header]: target } });
    preview.reset();
  };

  return (
    <section aria-label="Map columns" className={STEP_CARD}>
      <h2 className="text-fg text-base font-semibold">Choose where each column goes</h2>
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
            className="size-4"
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

      <FormError error={preview.error ?? cancel.error} />
      <div className="flex flex-wrap justify-between gap-2">
        <Button
          variant="ghost"
          busy={cancel.isPending}
          onClick={() => cancel.mutate(job.id, { onSuccess: onCancelled })}
        >
          Cancel import
        </Button>
        <Button
          disabled={problems.length > 0}
          busy={preview.isPending}
          onClick={() =>
            preview.mutate(
              { importId: job.id, mapping },
              { onSuccess: (result) => onPreviewed(choices, result.rows) },
            )
          }
        >
          Preview
        </Button>
      </div>
    </section>
  );
}

function Review({
  organizationId,
  job,
  choices,
  rows,
  onBack,
  onStarted,
  onCancelled,
}: {
  organizationId: string;
  job: ImportUploaded;
  choices: ImportChoices;
  rows: PreviewRow[];
  onBack: () => void;
  onStarted: () => void;
  onCancelled: () => void;
}) {
  const { start, cancel } = useImportMutations(organizationId);
  const counts = countOutcomes(rows);
  return (
    <section aria-label="Review the import" className={STEP_CARD}>
      <h2 className="text-fg text-base font-semibold">Check the preview, then start</h2>
      <p className="text-fg-muted text-sm">
        {job.filename} · {job.total_rows} rows. The first {rows.length} rows would give:{" "}
        {counts.created} new, {counts.updated} updated, {counts.skipped} skipped, {counts.failed}{" "}
        failing.
      </p>
      <PreviewTable rows={rows} />
      <FormError error={start.error ?? cancel.error} />
      <div className="flex flex-wrap justify-between gap-2">
        <div className="flex gap-2">
          <Button variant="secondary" onClick={onBack}>
            Back
          </Button>
          <Button
            variant="ghost"
            busy={cancel.isPending}
            onClick={() => cancel.mutate(job.id, { onSuccess: onCancelled })}
          >
            Cancel import
          </Button>
        </div>
        <Button
          busy={start.isPending}
          onClick={() =>
            start.mutate(
              { importId: job.id, mapping: buildMapping(choices) },
              { onSuccess: onStarted },
            )
          }
        >
          Start import
        </Button>
      </div>
    </section>
  );
}

/** How many preview rows would be created, updated, skipped or fail. */
export function countOutcomes(rows: PreviewRow[]) {
  const counts = { created: 0, updated: 0, skipped: 0, failed: 0 };
  for (const row of rows) counts[row.outcome] += 1;
  return counts;
}

const STEP_CARD = "border-line bg-surface space-y-4 rounded-xl border p-5 shadow-xs";

const OUTCOME_TONES: Record<PreviewRow["outcome"], BadgeTone> = {
  created: "success",
  updated: "info",
  skipped: "neutral",
  failed: "danger",
};

const OUTCOME_LABELS: Record<PreviewRow["outcome"], string> = {
  created: "New contact",
  updated: "Updates a contact",
  skipped: "Skipped",
  failed: "Fails",
};

export function PreviewTable({ rows }: { rows: PreviewRow[] }) {
  return (
    <div className="space-y-2">
      <Table>
        <caption className="sr-only">The first {rows.length} rows of the file</caption>
        <THead>
          <tr>
            <TH scope="col">Row</TH>
            <TH scope="col">Result</TH>
            <TH scope="col">Details</TH>
          </tr>
        </THead>
        <tbody>
          {rows.map((row) => (
            <TR key={row.row_number}>
              <TD className="tabular-nums">{row.row_number}</TD>
              <TD>
                <Badge tone={OUTCOME_TONES[row.outcome]}>{OUTCOME_LABELS[row.outcome]}</Badge>
              </TD>
              <TD className="text-fg-secondary">
                {row.error_code
                  ? `${rowProblem(row.error_code)}${row.column ? ` (column "${row.column}")` : ""}`
                  : Object.entries(row.values)
                      .map(([key, value]) => `${key}: ${value}`)
                      .join(" · ")}
              </TD>
            </TR>
          ))}
        </tbody>
      </Table>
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
  const confirm = useConfirm();
  if (job.isPending) return <Loading shape="detail" />;
  if (job.isError) return <QueryError query={job} what="this import" />;
  const data = job.data;
  const running = data.state === "queued" || data.state === "running";
  const finished = !running && data.state !== "uploaded";

  return (
    <section aria-label="Import progress" className={STEP_CARD}>
      <h2 className="text-fg text-base font-semibold">
        {data.filename}: {STATE_LABELS[data.state]}
      </h2>
      <div
        role="progressbar"
        aria-label="Rows processed"
        aria-valuemin={0}
        aria-valuemax={Math.max(data.total_rows, 1)}
        aria-valuenow={data.processed_rows}
        className="bg-muted h-2 overflow-hidden rounded-full"
      >
        <div
          className={cn(
            "h-full rounded-full transition-[width] duration-300",
            data.state === "failed" ? "bg-danger" : "bg-whatsapp",
          )}
          style={{
            width: `${Math.min(100, (data.processed_rows / Math.max(data.total_rows, 1)) * 100)}%`,
          }}
        />
      </div>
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
          <Button
            variant="danger"
            busy={cancel.isPending}
            onClick={async () => {
              const ok = await confirm({
                title: "Stop this import?",
                description:
                  "It stops after the rows it's working on. Rows already done stay, and the rest aren't imported.",
                confirmLabel: "Stop import",
                cancelLabel: "Keep importing",
                tone: "danger",
              });
              if (ok) cancel.mutate(importId);
            }}
          >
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
  if (errors.isPending) return <Loading shape="table" columns={4} />;
  if (errors.isError) return <QueryError query={errors} what="the error report" />;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium">Rows that were not imported</h3>
        <Button
          variant="secondary"
          size="sm"
          onClick={() =>
            downloadCsv(`import-${importId}-errors.csv`, [
              ["Row", "Column", "Problem"],
              ...errors.data.items.map((error) => [
                error.row_number,
                error.column ?? "",
                rowProblem(error.error_code),
              ]),
            ])
          }
        >
          <Download aria-hidden="true" />
          Download error report
        </Button>
      </div>
      <ul className="text-sm">
        {errors.data.items.map((error) => (
          <li key={error.id}>
            Row {error.row_number}: {rowProblem(error.error_code)}
            {error.column ? ` (column "${error.column}")` : ""}
          </li>
        ))}
      </ul>
      {errors.data.next_cursor ? (
        <p className="text-fg-muted text-xs">Only the first 100 are shown and downloaded.</p>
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
                <Button
                  variant="secondary"
                  size="sm"
                  aria-label={`Details for ${job.filename}`}
                  onClick={() => onOpen(job.id)}
                >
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
