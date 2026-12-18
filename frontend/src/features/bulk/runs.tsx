"use client";

import Link from "next/link";
import { useState } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, Notice, SelectField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { Badge } from "@/features/automation/shared";
import {
  type Run,
  runQuery,
  UNFINISHED,
  useRecipients,
  useRun,
  useRunControls,
  useRunEvents,
  useRuns,
} from "@/features/bulk/api";
import {
  exclusionLabel,
  percent,
  RUN_STATUS_LABELS,
  runReason,
  runTone,
} from "@/features/bulk/job-form";
import { BulkNav, formatTime, ProgressBar } from "@/features/bulk/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { usePrefetch } from "@/lib/query/prefetch";

const runLink = (id: string) => `/bulk-messaging/run/?id=${encodeURIComponent(id)}`;

export function RunHistory() {
  return (
    <RequirePermission permission="bulk.reports.read" what="bulk runs">
      {(organizationId) => <History organizationId={organizationId} />}
    </RequirePermission>
  );
}

function History({ organizationId }: { organizationId: string }) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const after = cursors[cursors.length - 1] ?? null;
  const runs = useRuns(organizationId, "", after);
  const prefetch = usePrefetch();
  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Bulk messaging" />
      <BulkNav current="/bulk-messaging/runs/" />
      {runs.isPending ? <Loading shape="table" columns={5} /> : null}
      {runs.isError ? <QueryError query={runs} what="runs" /> : null}
      {runs.data && runs.data.items.length === 0 ? (
        <p className="text-fg-muted text-sm">No runs yet.</p>
      ) : null}
      {runs.data && runs.data.items.length ? (
        <table className="w-full text-left text-sm">
          <thead className="text-fg-muted">
            <tr>
              <th className="py-2">Job</th>
              <th>Run</th>
              <th>Status</th>
              <th>Recipients</th>
              <th>Started</th>
            </tr>
          </thead>
          <tbody>
            {runs.data.items.map((run) => (
              <tr key={run.id} className="border-line-subtle border-t">
                <td className="py-2">{run.job_name}</td>
                <td>
                  <Link
                    className="underline"
                    href={runLink(run.id)}
                    {...prefetch(runQuery(organizationId, run.id))}
                  >
                    #{run.number}
                  </Link>{" "}
                  <span className="text-fg-muted">(v{run.job_version})</span>
                </td>
                <td>
                  <Badge tone={runTone(run.status)}>{RUN_STATUS_LABELS[run.status]}</Badge>
                </td>
                <td>
                  {run.eligible_recipients} of {run.total_recipients}
                </td>
                <td>{formatTime(run.started_at ?? run.scheduled_at ?? run.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      <div className="flex gap-2">
        {cursors.length > 1 ? (
          <Button variant="secondary" onClick={() => setCursors(cursors.slice(0, -1))}>
            Newer
          </Button>
        ) : null}
        {runs.data?.next_cursor ? (
          <Button
            variant="secondary"
            onClick={() => setCursors([...cursors, runs.data.next_cursor ?? null])}
          >
            Older
          </Button>
        ) : null}
      </div>
    </div>
  );
}

export function RunMonitor({ runId }: { runId: string }) {
  return (
    <RequirePermission permission="bulk.reports.read" what="bulk runs">
      {(organizationId) => <Monitor organizationId={organizationId} runId={runId} />}
    </RequirePermission>
  );
}

function Monitor({ organizationId, runId }: { organizationId: string; runId: string }) {
  const run = useRun(organizationId, runId);
  if (!runId) return <p className="text-fg-muted text-sm">No run chosen.</p>;
  if (run.isPending) return <Loading shape="detail" />;
  if (run.isError) return <QueryError query={run} what="this run" />;
  return <RunView organizationId={organizationId} run={run.data} />;
}

const DELIVERY_LABELS: Record<string, string> = {
  queued: "Waiting to send",
  accepted: "Accepted by WhatsApp",
  sent: "Sent",
  delivered: "Delivered",
  read: "Read",
  failed: "Failed",
  not_sent: "Not sent",
  unknown: "Unknown",
};

function RunView({ organizationId, run }: { organizationId: string; run: Run }) {
  const { can } = useAuth();
  const canControl = can("bulk.manage");
  const controls = useRunControls(organizationId, run.id);
  const confirm = useConfirm();
  const [notice, setNotice] = useState<string | null>(null);
  const live = UNFINISHED.includes(run.status);
  const progress = run.progress;
  const done = progress.submitted + progress.failed + progress.cancelled;
  const reason = runReason(run.status_reason);

  const act = async (action: "pause" | "resume" | "cancel", message: string) => {
    if (action === "cancel") {
      const ok = await confirm({
        title: "Cancel this run?",
        description: "Messages already sent stay sent. The rest are not sent.",
        confirmLabel: "Cancel run",
        cancelLabel: "Keep running",
        tone: "danger",
      });
      if (!ok) return;
    }
    setNotice(null);
    controls[action].mutate(undefined, { onSuccess: () => setNotice(message) });
  };
  const error = controls.pause.error ?? controls.resume.error ?? controls.cancel.error;

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title={`${run.job_name}, run #${run.number}`}>
        <Link href="/bulk-messaging/runs/" className="text-sm underline">
          All runs
        </Link>
      </PageHeader>

      <div className="flex flex-wrap items-center gap-3">
        <Badge tone={runTone(run.status)}>{RUN_STATUS_LABELS[run.status]}</Badge>
        {reason ? <span className="text-fg-secondary text-sm">{reason}</span> : null}
      </div>

      {canControl ? (
        <div className="flex flex-wrap gap-2">
          {run.status === "running" || run.status === "queued" ? (
            <Button
              variant="secondary"
              busy={controls.pause.isPending}
              onClick={() => act("pause", "Pausing after the current batch.")}
            >
              Pause
            </Button>
          ) : null}
          {run.status === "paused" ? (
            <Button busy={controls.resume.isPending} onClick={() => act("resume", "Resumed.")}>
              Resume
            </Button>
          ) : null}
          {live && run.status !== "cancel_requested" ? (
            <Button
              variant="danger"
              busy={controls.cancel.isPending}
              onClick={() => act("cancel", "Cancelling. Nothing more will be sent.")}
            >
              Cancel run
            </Button>
          ) : null}
        </div>
      ) : null}
      <FormError error={error} />
      {notice ? <Notice>{notice}</Notice> : null}

      <section className="space-y-2">
        <ProgressBar value={percent(done, run.eligible_recipients)} label="Run progress" />
        <p className="text-sm">
          {progress.submitted} of {run.eligible_recipients} queued for sending, {progress.failed}{" "}
          failed, {progress.cancelled} cancelled, {progress.pending} waiting. {progress.excluded} of{" "}
          {run.total_recipients} contacts were left out.
        </p>
        <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
          {Object.entries(progress.delivery ?? {}).map(([state, count]) => (
            <div key={state} className="bg-subtle rounded p-2">
              <dt className="text-fg-muted">{DELIVERY_LABELS[state] ?? state}</dt>
              <dd className="text-lg font-medium">{count}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="grid gap-4 text-sm sm:grid-cols-2">
        <div className="space-y-1">
          <p>
            <span className="text-fg-muted">From:</span> {run.display_phone_number}
            {run.quality_baseline
              ? ` (quality ${run.quality_baseline.toLowerCase()} at start)`
              : ""}
          </p>
          <p>
            <span className="text-fg-muted">Template:</span> {run.template_name} (
            {run.template_language}), job version {run.job_version}
          </p>
          {run.scheduled_at ? (
            <p>
              <span className="text-fg-muted">Scheduled for:</span> {formatTime(run.scheduled_at)}
            </p>
          ) : null}
          <p>
            <span className="text-fg-muted">Started:</span>{" "}
            {formatTime(run.started_at) || "Not yet"}
          </p>
          {run.finished_at ? (
            <p>
              <span className="text-fg-muted">Finished:</span> {formatTime(run.finished_at)}
            </p>
          ) : null}
        </div>
        {run.template_body ? (
          <p className="bg-subtle text-fg-secondary rounded p-3 whitespace-pre-wrap">
            {run.template_body}
          </p>
        ) : null}
      </section>

      {Object.keys(run.exclusion_counts).length ? (
        <section className="text-sm">
          <h2 className="font-medium">Left out</h2>
          <ul className="text-fg-secondary list-inside list-disc">
            {Object.entries(run.exclusion_counts).map(([why, count]) => (
              <li key={why}>
                {count}: {exclusionLabel(why)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <Recipients organizationId={organizationId} runId={run.id} live={live} />
      <Events organizationId={organizationId} runId={run.id} live={live} />
    </div>
  );
}

const STATES = [
  ["", "Everyone"],
  ["failed", "Failed"],
  ["excluded", "Left out"],
  ["submitted", "Queued for sending"],
  ["pending", "Waiting"],
  ["cancelled", "Cancelled"],
] as const;

function Recipients({
  organizationId,
  runId,
  live,
}: {
  organizationId: string;
  runId: string;
  live: boolean;
}) {
  const [state, setState] = useState("");
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const after = cursors[cursors.length - 1] ?? null;
  const recipients = useRecipients(organizationId, runId, state, after, live);
  return (
    <section className="space-y-3">
      <div className="flex items-end justify-between gap-3">
        <h2 className="font-medium">Recipients</h2>
        <SelectField
          label="Show"
          value={state}
          className="w-48"
          onChange={(event) => {
            setState(event.target.value);
            setCursors([null]);
          }}
        >
          {STATES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </SelectField>
      </div>
      {recipients.isError ? <QueryError query={recipients} what="recipients" /> : null}
      <table className="w-full text-left text-sm">
        <thead className="text-fg-muted">
          <tr>
            <th className="py-2">Contact</th>
            <th>Number</th>
            <th>Status</th>
            <th>Detail</th>
          </tr>
        </thead>
        <tbody>
          {(recipients.data?.items ?? []).map((recipient) => (
            <tr key={recipient.id} className="border-line-subtle border-t">
              <td className="py-2">{recipient.display_name ?? "No name"}</td>
              <td>{recipient.e164 ?? ""}</td>
              <td>
                {recipient.state === "submitted" && recipient.delivery
                  ? (DELIVERY_LABELS[recipient.delivery] ?? recipient.delivery)
                  : recipient.state === "excluded"
                    ? "Left out"
                    : recipient.state}
              </td>
              <td className="text-fg-secondary">
                {recipient.error_code
                  ? `WhatsApp error ${recipient.error_code}`
                  : exclusionLabel(recipient.reason)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex gap-2">
        {cursors.length > 1 ? (
          <Button variant="secondary" onClick={() => setCursors(cursors.slice(0, -1))}>
            Previous
          </Button>
        ) : null}
        {recipients.data?.next_cursor ? (
          <Button
            variant="secondary"
            onClick={() => setCursors([...cursors, recipients.data.next_cursor ?? null])}
          >
            Next
          </Button>
        ) : null}
      </div>
    </section>
  );
}

const EVENT_LABELS: Record<string, string> = {
  created: "Run created",
  prepared: "Audience worked out",
  started: "Sending started",
  pause_requested: "Pause asked for",
  paused: "Paused",
  auto_paused: "Paused automatically",
  resumed: "Resumed",
  held: "Waiting",
  cancel_requested: "Cancel asked for",
  cancelled: "Cancelled",
  completed: "Completed",
  failed: "Failed",
};

function Events({
  organizationId,
  runId,
  live,
}: {
  organizationId: string;
  runId: string;
  live: boolean;
}) {
  const events = useRunEvents(organizationId, runId, live);
  if (!events.data?.length) return null;
  return (
    <section className="space-y-2 text-sm">
      <h2 className="font-medium">History</h2>
      <ol className="space-y-1">
        {events.data.map((event) => (
          <li key={event.id}>
            <span className="text-fg-muted">{formatTime(event.occurred_at)}</span>{" "}
            {EVENT_LABELS[event.event_type] ?? event.event_type}
            {event.reason ? `: ${runReason(event.reason) ?? event.reason}` : ""}
          </li>
        ))}
      </ol>
    </section>
  );
}
