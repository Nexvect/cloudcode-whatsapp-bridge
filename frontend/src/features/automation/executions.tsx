"use client";

import Link from "next/link";
import { useState } from "react";

import { Button, SelectField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { useExecutions, type Execution, type ExecutionStatus } from "@/features/automation/api";
import { ACTION_LABELS, REASON_LABELS, TRIGGER_LABELS } from "@/features/automation/rule-form";
import { AutomationNav, Badge } from "@/features/automation/shared";
import { RequirePermission } from "@/features/settings/require-permission";

export const STATUS_LABELS: Record<ExecutionStatus, string> = {
  succeeded: "Done",
  partially_failed: "Partly failed",
  failed: "Failed",
  skipped: "Skipped",
  dry_run: "Dry run",
};

const STATUS_TONES = {
  succeeded: "green",
  partially_failed: "amber",
  failed: "red",
  skipped: "gray",
  dry_run: "amber",
} as const;

export function ExecutionLog() {
  return (
    <RequirePermission permission="automation.read" what="automations">
      {(organizationId) => <Log organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Log({ organizationId }: { organizationId: string }) {
  const [status, setStatus] = useState("");
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const after = cursors[cursors.length - 1] ?? null;
  const executions = useExecutions(organizationId, status, after);
  const next = executions.data?.next_cursor ?? null;

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Automations" />
      <AutomationNav current="/automations/log/" />
      <p className="text-fg-muted text-sm">
        Every time a rule acted, was skipped or ran in dry run, newest first. Message text is not
        kept here.
      </p>
      <SelectField
        label="Show"
        value={status}
        className="max-w-xs"
        onChange={(event) => {
          setStatus(event.target.value);
          setCursors([null]);
        }}
      >
        <option value="">Every run</option>
        {Object.entries(STATUS_LABELS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </SelectField>

      {executions.isPending ? <Loading shape="table" columns={5} /> : null}
      {executions.isError ? <QueryError query={executions} what="the run log" /> : null}
      {executions.data && executions.data.items.length === 0 ? (
        <p className="text-fg-muted text-sm">No runs yet.</p>
      ) : null}

      <ul className="space-y-3">
        {executions.data?.items.map((execution) => (
          <ExecutionRow key={execution.id} execution={execution} />
        ))}
      </ul>

      <div className="flex gap-2">
        <Button
          variant="secondary"
          disabled={cursors.length < 2}
          onClick={() => setCursors(cursors.slice(0, -1))}
        >
          Previous
        </Button>
        <Button
          variant="secondary"
          disabled={!next}
          onClick={() => next && setCursors([...cursors, next])}
        >
          Next
        </Button>
      </div>
    </div>
  );
}

function ExecutionRow({ execution }: { execution: Execution }) {
  return (
    <li className="border-line space-y-1 rounded border p-3 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <Badge tone={STATUS_TONES[execution.status]}>{STATUS_LABELS[execution.status]}</Badge>
        <span className="font-medium">{execution.rule_name ?? "Deleted rule"}</span>
        <span className="text-fg-muted">{TRIGGER_LABELS[execution.trigger]}</span>
        <time dateTime={execution.started_at} className="text-fg-muted">
          {new Date(execution.started_at).toLocaleString()}
        </time>
      </p>
      {execution.skip_reason ? (
        <p className="text-fg-muted">
          {REASON_LABELS[execution.skip_reason] ?? execution.skip_reason}
        </p>
      ) : null}
      {execution.actions.length > 0 ? (
        <ul className="list-disc pl-5">
          {execution.actions.map((action) => (
            <li key={action.position}>
              {ACTION_LABELS[action.action_type as keyof typeof ACTION_LABELS] ??
                action.action_type}
              : {action.outcome.replace("_", " ")}
              {action.error_code
                ? ` (${REASON_LABELS[action.error_code] ?? action.error_code})`
                : ""}
            </li>
          ))}
        </ul>
      ) : null}
      <Link href={`/inbox/?id=${execution.conversation_id}`} className="text-xs underline">
        Open the conversation
      </Link>
    </li>
  );
}
