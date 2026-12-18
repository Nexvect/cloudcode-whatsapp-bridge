"use client";

/**
 * Reports: inbox activity and response times, bulk run outcomes and automation activity for a
 * period of days in the organization's time zone (at most 92 days).
 */
import { Download } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";

import { BarChart } from "@/components/ui/bar-chart";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { EmptyState } from "@/components/ui/empty-state";
import { SelectField, TextField } from "@/components/ui/form";
import { PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TD, TH, THead, TR } from "@/components/ui/table";
import {
  formatDuration,
  lastDays,
  percentChange,
  previousPeriod,
  toCsv,
  useAutomationReport,
  useBulkReport,
  useInboxReport,
  type InboxReport,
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
        <div role="group" aria-label="Quick periods" className="flex gap-1">
          {[7, 30, 90].map((days) => {
            const quick = lastDays(days);
            const active = quick.firstDay === period.firstDay && quick.lastDay === period.lastDay;
            return (
              <Button
                key={days}
                type="button"
                size="sm"
                variant={active ? "secondary" : "ghost"}
                aria-pressed={active}
                onClick={() => setPeriod(quick)}
              >
                Last {days} days
              </Button>
            );
          })}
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

function Section({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="mb-10" aria-label={title}>
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-fg text-base font-semibold">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

/**
 * A KPI tile. `change` is the percent against the previous period of the same length;
 * `lowerIsBetter` flips its colour for times, where going down is good.
 */
function Stat({
  label,
  value,
  change,
  lowerIsBetter = false,
}: {
  label: string;
  value: ReactNode;
  change?: number | null;
  lowerIsBetter?: boolean;
}) {
  const good =
    change === null || change === undefined ? null : lowerIsBetter ? change < 0 : change > 0;
  return (
    <Card className="p-4">
      <p className="text-fg-muted text-xs">{label}</p>
      <p className="text-fg mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      {change === null || change === undefined ? null : (
        <p
          className={cn(
            "mt-1 text-xs tabular-nums",
            change === 0 ? "text-fg-muted" : good ? "text-success-fg" : "text-danger-fg",
          )}
        >
          {change > 0 ? "+" : ""}
          {change}% vs previous period
        </p>
      )}
    </Card>
  );
}

function LoadingReport() {
  return (
    <>
      <p role="status" className="sr-only">
        Loading this report…
      </p>
      <Skeleton className="h-24 w-full" />
    </>
  );
}

function StatSkeletons({ count }: { count: number }) {
  return (
    <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
      <p role="status" className="sr-only">
        Loading this report…
      </p>
      {Array.from({ length: count }, (_, index) => (
        <Card key={index} className="p-4">
          <Skeleton className="h-3 w-24" />
          <Skeleton className="mt-2 h-7 w-16" />
        </Card>
      ))}
    </div>
  );
}

function downloadCsv(filename: string, rows: Array<Array<string | number>>) {
  const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function inboxCsvRows(report: InboxReport): Array<Array<string | number>> {
  return [
    ["Day", "Opened", "Resolved", "Messages in", "Messages out"],
    ...report.days.map((day) => [
      day.day,
      day.opened,
      day.resolved,
      day.inbound_messages,
      day.outbound_messages,
    ]),
  ];
}

function InboxSection(props: { organizationId: string; period: Period; teamId: string }) {
  const report = useInboxReport(props.organizationId, props.period, props.teamId);
  const previous = useInboxReport(
    props.organizationId,
    previousPeriod(props.period),
    props.teamId,
  ).data;
  const data = report.data;
  return (
    <Section
      title="Inbox"
      actions={
        data && data.days.length > 0 ? (
          <Button
            variant="secondary"
            size="sm"
            onClick={() =>
              downloadCsv(
                `inbox-${props.period.firstDay}-to-${props.period.lastDay}.csv`,
                inboxCsvRows(data),
              )
            }
          >
            <Download aria-hidden="true" />
            Export CSV
          </Button>
        ) : null
      }
    >
      {report.isPending ? (
        <StatSkeletons count={8} />
      ) : report.isError ? (
        <QueryError query={report} what="this report" />
      ) : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat
              label="Conversations opened"
              value={report.data.opened}
              change={percentChange(report.data.opened, previous?.opened)}
            />
            <Stat
              label="Resolved"
              value={report.data.resolved}
              change={percentChange(report.data.resolved, previous?.resolved)}
            />
            <Stat label="Reopened" value={report.data.reopened} />
            <Stat
              label="Messages in / out"
              value={`${report.data.inbound_messages} / ${report.data.outbound_messages}`}
            />
            <Stat
              label="Median first response"
              value={formatDuration(report.data.first_response.median_seconds)}
              lowerIsBetter
              change={percentChange(
                report.data.first_response.median_seconds ?? 0,
                previous?.first_response.median_seconds ?? undefined,
              )}
            />
            <Stat
              label="Average first response"
              value={formatDuration(report.data.first_response.average_seconds)}
            />
            <Stat
              label="Median time to resolve"
              value={formatDuration(report.data.resolution.median_seconds)}
              lowerIsBetter
              change={percentChange(
                report.data.resolution.median_seconds ?? 0,
                previous?.resolution.median_seconds ?? undefined,
              )}
            />
            <Stat
              label="Average time to resolve"
              value={formatDuration(report.data.resolution.average_seconds)}
            />
          </div>
          <p className="text-fg-muted mb-4 text-xs">
            First response: from a new conversation to the first reply typed by a person in the
            inbox. Automatic and bulk messages do not count. Days are in{" "}
            {report.data.period.timezone}. Changes compare with the same number of days just before.
          </p>
          {report.data.days.length === 0 ? (
            <EmptyState title="No inbox activity in this period." />
          ) : (
            <>
              <Card className="mb-4 grid gap-6 p-4 md:grid-cols-2">
                <BarChart
                  title="Messages per day"
                  series={[
                    { key: "in", label: "In", colorClass: "bg-info" },
                    { key: "out", label: "Out", colorClass: "bg-whatsapp" },
                  ]}
                  data={report.data.days.map((day) => ({
                    label: day.day,
                    values: { in: day.inbound_messages, out: day.outbound_messages },
                  }))}
                />
                <BarChart
                  title="Conversations per day"
                  series={[
                    { key: "opened", label: "Opened", colorClass: "bg-note" },
                    { key: "resolved", label: "Resolved", colorClass: "bg-success" },
                  ]}
                  data={report.data.days.map((day) => ({
                    label: day.day,
                    values: { opened: day.opened, resolved: day.resolved },
                  }))}
                />
              </Card>
              <details className="group">
                <summary className="text-fg-secondary hover:text-fg cursor-pointer text-sm">
                  Show the numbers per day
                </summary>
                <div className="mt-3">
                  <Table>
                    <caption className="sr-only">Inbox activity per day</caption>
                    <THead>
                      <tr>
                        <TH>Day</TH>
                        <TH className="text-right">Opened</TH>
                        <TH className="text-right">Resolved</TH>
                        <TH className="text-right">Messages in</TH>
                        <TH className="text-right">Messages out</TH>
                      </tr>
                    </THead>
                    <tbody>
                      {report.data.days.map((day) => (
                        <TR key={day.day}>
                          <TD className="tabular-nums">{day.day}</TD>
                          <TD className="text-right tabular-nums">{day.opened}</TD>
                          <TD className="text-right tabular-nums">{day.resolved}</TD>
                          <TD className="text-right tabular-nums">{day.inbound_messages}</TD>
                          <TD className="text-right tabular-nums">{day.outbound_messages}</TD>
                        </TR>
                      ))}
                    </tbody>
                  </Table>
                </div>
              </details>
            </>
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
        <LoadingReport />
      ) : report.isError ? (
        <QueryError query={report} what="this report" />
      ) : report.data.runs.length === 0 ? (
        <EmptyState title="No bulk runs started in this period." />
      ) : (
        <>
          <Table>
            <caption className="sr-only">Bulk runs started in this period</caption>
            <THead>
              <tr>
                <TH>Run</TH>
                <TH>Status</TH>
                <TH className="text-right">Recipients</TH>
                <TH>Delivery</TH>
              </tr>
            </THead>
            <tbody>
              {report.data.runs.map((run) => (
                <TR key={run.run_id}>
                  <TD>
                    <Link
                      className="text-link underline"
                      href={`/bulk-messaging/run/?id=${run.run_id}`}
                    >
                      {run.job_name} #{run.number}
                    </Link>
                  </TD>
                  <TD>
                    <Badge>{run.status.replace(/_/g, " ")}</Badge>
                  </TD>
                  <TD className="text-right tabular-nums">
                    {run.eligible_recipients} of {run.total_recipients}
                  </TD>
                  <TD className="text-fg-secondary">{describeCounts(run.by_delivery)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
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
        <LoadingReport />
      ) : report.isError ? (
        <QueryError query={report} what="this report" />
      ) : report.data.rules.length === 0 ? (
        <EmptyState title="No automation ran in this period." />
      ) : (
        <>
          <Table>
            <caption className="sr-only">Automation rules that ran in this period</caption>
            <THead>
              <tr>
                <TH>Rule</TH>
                <TH className="text-right">Runs</TH>
                <TH>Outcome</TH>
                <TH className="text-right">Failed actions</TH>
              </tr>
            </THead>
            <tbody>
              {report.data.rules.map((rule) => (
                <TR key={rule.rule_id}>
                  <TD>{rule.rule_name}</TD>
                  <TD className="text-right tabular-nums">{rule.executions}</TD>
                  <TD className="text-fg-secondary">{describeCounts(rule.by_status)}</TD>
                  <TD
                    className={cn(
                      "text-right tabular-nums",
                      rule.failed_actions > 0 && "text-danger-fg font-medium",
                    )}
                  >
                    {rule.failed_actions}
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
          {report.data.failures.length > 0 ? (
            <ul className="text-fg-secondary mt-4 list-disc pl-5 text-sm">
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
