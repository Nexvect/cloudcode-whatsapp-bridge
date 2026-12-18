"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { Badge } from "@/features/automation/shared";
import { useJobMutations, useJobs, usePreview, type Job, type Preview } from "@/features/bulk/api";
import { exclusionLabel, RUN_STATUS_LABELS, runTone } from "@/features/bulk/job-form";
import { BulkNav, formatTime, useSenders, useTemplateMap } from "@/features/bulk/shared";
import { RequirePermission } from "@/features/settings/require-permission";

export function BulkJobs() {
  return (
    <RequirePermission permission="bulk.manage" what="bulk messaging">
      {(organizationId) => <Jobs organizationId={organizationId} />}
    </RequirePermission>
  );
}

const STATUS_LABELS: Record<Job["status"], string> = {
  draft: "Draft",
  active: "Ready",
  archived: "Archived",
};

function Jobs({ organizationId }: { organizationId: string }) {
  const jobs = useJobs(organizationId);
  const templates = useTemplateMap(organizationId);
  const senders = useSenders(organizationId);
  const mutations = useJobMutations(organizationId);
  const [notice, setNotice] = useState<string | null>(null);
  const [starting, setStarting] = useState<string | null>(null);

  const error =
    mutations.activate.error ?? mutations.clone.error ?? mutations.archive.error ?? null;

  const activate = (job: Job) => {
    setNotice(null);
    mutations.activate.mutate(job, {
      onSuccess: (saved) => setNotice(`${saved.name} is ready to run.`),
    });
  };
  const clone = (job: Job) => {
    setNotice(null);
    mutations.clone.mutate(job.id, {
      onSuccess: (copy) => setNotice(`${copy.name} was made as a draft.`),
    });
  };
  const archive = (job: Job) => {
    if (!window.confirm(`Archive "${job.name}"? Its past runs stay in the run history.`)) return;
    setNotice(null);
    mutations.archive.mutate(job.id, { onSuccess: () => setNotice(`${job.name} was archived.`) });
  };

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Bulk messaging">
        <Link
          href="/bulk-messaging/edit/"
          className="rounded bg-gray-900 px-3 py-2 text-sm font-medium text-white"
        >
          New job
        </Link>
      </PageHeader>
      <BulkNav current="/bulk-messaging/" />
      <p className="text-sm text-gray-600">
        A job is a saved template message and audience. Each time you run it, the audience is worked
        out again and each eligible number gets the message once. Contacts who opted out or are on
        the do-not-message list are never sent to.
      </p>

      <FormError error={error} />
      {notice ? <Notice>{notice}</Notice> : null}
      {jobs.isPending ? <Loading /> : null}
      <FormError error={jobs.error} />
      {jobs.data && jobs.data.length === 0 ? (
        <p className="rounded border border-dashed border-gray-300 p-6 text-sm text-gray-600">
          No jobs yet. Make one to send an approved template to a group of contacts.
        </p>
      ) : null}

      <ul className="space-y-3">
        {(jobs.data ?? []).map((job) => {
          const template = templates.get(job.definition.template_id);
          const sender = senders.find((s) => s.id === job.definition.phone_number_id);
          const run = job.last_run;
          return (
            <li key={job.id} className="rounded border border-gray-200 p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1">
                  <p className="font-medium">
                    {job.name}{" "}
                    <Badge tone={job.status === "active" ? "green" : "gray"}>
                      {STATUS_LABELS[job.status]}
                    </Badge>
                  </p>
                  <p className="text-sm text-gray-600">
                    {template ? `${template.name} (${template.language})` : "Template"} from{" "}
                    {sender?.label ?? "a number"}, version {job.latest_version}
                  </p>
                  {run ? (
                    <p className="text-sm">
                      Last run{" "}
                      <Link
                        className="underline"
                        href={`/bulk-messaging/run/?id=${encodeURIComponent(run.id)}`}
                      >
                        #{run.number}
                      </Link>{" "}
                      <Badge tone={runTone(run.status)}>{RUN_STATUS_LABELS[run.status]}</Badge>{" "}
                      <span className="text-gray-600">{formatTime(run.created_at)}</span>
                    </p>
                  ) : (
                    <p className="text-sm text-gray-600">Never run.</p>
                  )}
                </div>
                <div className="flex flex-wrap gap-2">
                  {job.status === "active" ? (
                    <Button onClick={() => setStarting(starting === job.id ? null : job.id)}>
                      Run
                    </Button>
                  ) : (
                    <Button busy={mutations.activate.isPending} onClick={() => activate(job)}>
                      Mark ready
                    </Button>
                  )}
                  <Link
                    href={`/bulk-messaging/edit/?id=${encodeURIComponent(job.id)}`}
                    className="rounded border border-gray-300 px-3 py-2 text-sm font-medium"
                  >
                    Edit
                  </Link>
                  <Button variant="secondary" onClick={() => clone(job)}>
                    Copy
                  </Button>
                  <Button variant="danger" onClick={() => archive(job)}>
                    Archive
                  </Button>
                </div>
              </div>
              {starting === job.id ? (
                <StartRun
                  organizationId={organizationId}
                  job={job}
                  senderLabel={sender?.label ?? "the chosen number"}
                  templateName={template?.name ?? "the template"}
                  onClose={() => setStarting(null)}
                />
              ) : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/**
 * Checks who would get the message right now, then asks for a final yes. The idempotency key
 * is made once per panel, so a double click or a retried request starts one run, not two.
 */
function StartRun({
  organizationId,
  job,
  senderLabel,
  templateName,
  onClose,
}: {
  organizationId: string;
  job: Job;
  senderLabel: string;
  templateName: string;
  onClose: () => void;
}) {
  const router = useRouter();
  const preview = usePreview(organizationId);
  const { start } = useJobMutations(organizationId);
  const [scheduledAt, setScheduledAt] = useState("");
  const [key] = useState(() => `run-${job.id}-${Date.now().toString(36)}`);
  const result: Preview | undefined = preview.data;

  const begin = () => {
    start.mutate(
      {
        job,
        scheduledAt: scheduledAt ? new Date(scheduledAt).toISOString() : null,
        idempotencyKey: key,
      },
      { onSuccess: (run) => router.push(`/bulk-messaging/run/?id=${encodeURIComponent(run.id)}`) },
    );
  };

  return (
    <div className="mt-4 space-y-3 rounded bg-gray-50 p-4 text-sm">
      {!result ? (
        <div className="flex flex-wrap items-center gap-3">
          <p>First, check who would get {templateName} right now.</p>
          <Button
            variant="secondary"
            busy={preview.isPending}
            onClick={() => preview.mutate(job.definition)}
          >
            Check audience
          </Button>
        </div>
      ) : (
        <>
          <p className="font-medium">
            {result.eligible} of {result.total} contacts would get {templateName} from {senderLabel}
            .
          </p>
          {Object.keys(result.excluded).length ? (
            <ul className="list-inside list-disc text-gray-700">
              {Object.entries(result.excluded).map(([reason, count]) => (
                <li key={reason}>
                  {count} left out: {exclusionLabel(reason)}
                </li>
              ))}
            </ul>
          ) : null}
          {result.template_problem ? (
            <p role="alert" className="text-red-800">
              This job cannot run now: {result.template_problem.replaceAll("_", " ")}.
            </p>
          ) : null}
          {result.too_many ? (
            <p role="alert" className="text-red-800">
              The audience is larger than {result.max_recipients} contacts, the most one run may
              hold.
            </p>
          ) : null}
          <TextField
            label="Send later (optional)"
            type="datetime-local"
            value={scheduledAt}
            onChange={(event) => setScheduledAt(event.target.value)}
            hint="Leave empty to start now. Runs can be scheduled up to 30 days ahead."
            className="max-w-xs"
          />
          <div className="flex gap-2">
            <Button
              busy={start.isPending}
              disabled={
                result.eligible === 0 || Boolean(result.template_problem) || result.too_many
              }
              onClick={begin}
            >
              {scheduledAt
                ? `Schedule for ${result.eligible} contacts`
                : `Send to ${result.eligible} contacts`}
            </Button>
            <Button variant="secondary" onClick={onClose}>
              Not now
            </Button>
          </div>
        </>
      )}
      <FormError error={preview.error ?? start.error} />
    </div>
  );
}
