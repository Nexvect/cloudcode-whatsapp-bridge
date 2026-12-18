"use client";

/**
 * Reports: inbox activity and response times, bulk run outcomes and automation activity for a
 * period of days in the organization's time zone (at most 92 days).
 */
import Link from "next/link";
import { useState, type ReactNode } from "react";

import { SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  formatDuration,
  lastDays,
  useAutomationReport,
  useBulkReport,
  useInboxReport,
  type Period,
} from "@/features/reports/api";
import { useTeams } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

export function Reports() {
  return (
    <RequirePermission permission="reports.read" what="reports">
      {(organizationId) => <ReportsPage organizationId={organizationId} />}
    </RequirePermission>
  );
}

function ReportsPage({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const [period, setPeriod] = useState<Period>(() => lastDays(7));
  const [teamId, setTeamId] = useState("");
  const teams = useTeams(organizationId);

  return (
    <>
      <PageHeader title="Reports" />
      <form
        aria-label="Report period"
        className="mb-6 flex flex-wrap items-end gap-3"
        onSubmit={(event) => event.preventDefault()}
      >
        <TextField
          label="From"
          name="first_day"
          type="date"
          value={period.firstDay}
          onChange={(event) => setPeriod({ ...period, firstDay: event.target.value })}
        />
        <TextField
          label="To"
          name="last_day"
          type="date"
          value={period.lastDay}
          onChange={(event) => setPeriod({ ...period, lastDay: event.target.value })}
        />
        <SelectField label="Team" value={teamId} onChange={(e) => setTeamId(e.target.value)}>
          <option value="">All teams</option>
          {(teams.data ?? []).map((team) => (
            <option key={team.id} value={team.id}>
              {team.name}
            </option>
          ))}
        </SelectField>
        <div className="flex gap-2 text-sm">
          {[7, 30, 90].map((days) => (
            <button
              key={days}
              type="button"
              className="text-link underline"
              onClick={() => setPeriod(lastDays(days))}
            >
              Last {days} days
            </button>
          ))}
        </div>
      </form>
      <InboxSection organizationId={organizationId} period={period} teamId={teamId} />
      {can("bulk.reports.read") ? (
        <BulkSection organizationId={organizationId} period={period} />
      ) : null}
      <AutomationSection organizationId={organizationId} period={period} />
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mb-8" aria-label={title}>
      <h2 className="mb-3 text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="border-line rounded border p-3">
      <p className="text-fg-muted text-xs">{label}</p>
      <p className="text-xl font-semibold">{value}</p>
    </div>
  );
}

function InboxSection(props: { organizationId: string; period: Period; teamId: string }) {
  const report = useInboxReport(props.organizationId, props.period, props.teamId);
  return (
    <Section title="Inbox">
      {report.isPending ? (
        <Loading />
      ) : report.isError ? (
        <QueryError query={report} what="this report" />
      ) : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Conversations opened" value={report.data.opened} />
            <Stat label="Resolved" value={report.data.resolved} />
            <Stat label="Reopened" value={report.data.reopened} />
            <Stat
              label="Messages in / out"
              value={`${report.data.inbound_messages} / ${report.data.outbound_messages}`}
            />
            <Stat
              label="Median first response"
              value={formatDuration(report.data.first_response.median_seconds)}
            />
            <Stat
              label="Average first response"
              value={formatDuration(report.data.first_response.average_seconds)}
            />
            <Stat
              label="Median time to resolve"
              value={formatDuration(report.data.resolution.median_seconds)}
            />
            <Stat
              label="Average time to resolve"
              value={formatDuration(report.data.resolution.average_seconds)}
            />
          </div>
          <p className="text-fg-muted mb-3 text-xs">
            First response: from a new conversation to the first reply typed by a person in the
            inbox. Automatic and bulk messages do not count. Days are in{" "}
            {report.data.period.timezone}.
          </p>
          {report.data.days.length === 0 ? (
            <p className="text-fg-muted text-sm">No inbox activity in this period.</p>
          ) : (
            <table className="w-full text-left text-sm">
              <thead className="text-fg-muted border-b">
                <tr>
                  <th className="py-2">Day</th>
                  <th>Opened</th>
                  <th>Resolved</th>
                  <th>Messages in</th>
                  <th>Messages out</th>
                </tr>
              </thead>
              <tbody>
                {report.data.days.map((day) => (
                  <tr key={day.day} className="border-b">
                    <td className="py-1.5">{day.day}</td>
                    <td>{day.opened}</td>
                    <td>{day.resolved}</td>
                    <td>{day.inbound_messages}</td>
                    <td>{day.outbound_messages}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </Section>
  );
}

function BulkSection(props: { organizationId: string; period: Period }) {
  const report = useBulkReport(props.organizationId, props.period, true);
  return (
    <Section title="Bulk messaging">
      {report.isPending ? (
        <Loading />
      ) : report.isError ? (
        <QueryError query={report} what="this report" />
      ) : report.data.runs.length === 0 ? (
        <p className="text-fg-muted text-sm">No bulk runs started in this period.</p>
      ) : (
        <>
          <table className="w-full text-left text-sm">
            <thead className="text-fg-muted border-b">
              <tr>
                <th className="py-2">Run</th>
                <th>Status</th>
                <th>Recipients</th>
                <th>Delivery</th>
              </tr>
            </thead>
            <tbody>
              {report.data.runs.map((run) => (
                <tr key={run.run_id} className="border-b align-top">
                  <td className="py-1.5">
                    <Link
                      className="text-link underline"
                      href={`/bulk-messaging/run/?id=${run.run_id}`}
                    >
                      {run.job_name} #{run.number}
                    </Link>
                  </td>
                  <td>{run.status}</td>
                  <td>
                    {run.eligible_recipients} of {run.total_recipients}
                  </td>
                  <td className="text-fg-secondary">{describeCounts(run.by_delivery)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {report.data.truncated ? (
            <p className="text-fg-muted mt-2 text-xs">Showing the newest 200 runs.</p>
          ) : null}
        </>
      )}
    </Section>
  );
}

function AutomationSection(props: { organizationId: string; period: Period }) {
  const report = useAutomationReport(props.organizationId, props.period);
  return (
    <Section title="Automations">
      {report.isPending ? (
        <Loading />
      ) : report.isError ? (
        <QueryError query={report} what="this report" />
      ) : report.data.rules.length === 0 ? (
        <p className="text-fg-muted text-sm">No automation ran in this period.</p>
      ) : (
        <>
          <table className="mb-4 w-full text-left text-sm">
            <thead className="text-fg-muted border-b">
              <tr>
                <th className="py-2">Rule</th>
                <th>Runs</th>
                <th>Outcome</th>
                <th>Failed actions</th>
              </tr>
            </thead>
            <tbody>
              {report.data.rules.map((rule) => (
                <tr key={rule.rule_id} className="border-b">
                  <td className="py-1.5">{rule.rule_name}</td>
                  <td>{rule.executions}</td>
                  <td className="text-fg-secondary">{describeCounts(rule.by_status)}</td>
                  <td>{rule.failed_actions}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {report.data.failures.length > 0 ? (
            <ul className="text-fg-secondary list-disc pl-5 text-sm">
              {report.data.failures.map((failure) => (
                <li key={`${failure.action_type}-${failure.error_code ?? ""}`}>
                  {failure.action_type} failed {failure.count}×
                  {failure.error_code ? ` (${failure.error_code})` : ""}
                </li>
              ))}
            </ul>
          ) : null}
        </>
      )}
    </Section>
  );
}

/** {"delivered": 3, "read": 2} → "delivered 3 · read 2" */
export function describeCounts(counts: Record<string, number>): string {
  const parts = Object.entries(counts).map(([key, value]) => `${key.replace(/_/g, " ")} ${value}`);
  return parts.length ? parts.join(" · ") : "—";
}
