import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";

export type InboxReport = Schemas["InboxReportRead"];
export type BulkReport = Schemas["BulkReportRead"];
export type AutomationReport = Schemas["AutomationReportRead"];
export type Period = { firstDay: string; lastDay: string };

function query(period: Period, extra: Record<string, string> = {}): string {
  const params = new URLSearchParams({
    first_day: period.firstDay,
    last_day: period.lastDay,
    ...extra,
  });
  return params.toString();
}

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}/reports`;

export function useInboxReport(organizationId: string, period: Period, teamId: string) {
  return useQuery({
    queryKey: [organizationId, "reports", "inbox", period, teamId],
    queryFn: () =>
      apiFetch<InboxReport>(
        `${base(organizationId)}/inbox?${query(period, teamId ? { team_id: teamId } : {})}`,
      ),
    placeholderData: keepPreviousData,
  });
}

export function useBulkReport(organizationId: string, period: Period, enabled: boolean) {
  return useQuery({
    queryKey: [organizationId, "reports", "bulk", period],
    queryFn: () => apiFetch<BulkReport>(`${base(organizationId)}/bulk?${query(period)}`),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useAutomationReport(organizationId: string, period: Period) {
  return useQuery({
    queryKey: [organizationId, "reports", "automation", period],
    queryFn: () =>
      apiFetch<AutomationReport>(`${base(organizationId)}/automation?${query(period)}`),
    placeholderData: keepPreviousData,
  });
}

/** "2026-12-18" for a Date, in the browser's local calendar. */
export function isoDay(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function lastDays(days: number, today: Date = new Date()): Period {
  const first = new Date(today);
  first.setDate(first.getDate() - (days - 1));
  return { firstDay: isoDay(first), lastDay: isoDay(today) };
}

/** The same number of days just before `period`, to compare against. */
export function previousPeriod(period: Period): Period {
  const first = new Date(`${period.firstDay}T00:00:00`);
  const last = new Date(`${period.lastDay}T00:00:00`);
  const days = Math.round((last.getTime() - first.getTime()) / 86_400_000) + 1;
  const previousLast = new Date(first);
  previousLast.setDate(previousLast.getDate() - 1);
  const previousFirst = new Date(previousLast);
  previousFirst.setDate(previousFirst.getDate() - (days - 1));
  return { firstDay: isoDay(previousFirst), lastDay: isoDay(previousLast) };
}

/** Change against the previous period as a whole percent, or null when there is nothing to compare. */
export function percentChange(current: number, previous: number | undefined): number | null {
  if (previous === undefined || previous === 0) return null;
  return Math.round(((current - previous) / previous) * 100);
}

/**
 * Rows to CSV. Every cell is quoted so commas and quotes stay safe, and text that starts like a
 * formula (= + - @) gets a leading apostrophe so a spreadsheet shows it rather than runs it.
 */
export function toCsv(rows: Array<Array<string | number>>): string {
  const cell = (value: string | number) => {
    const text =
      typeof value === "string" && /^[=+\-@\t\r]/.test(value) ? `'${value}` : String(value);
    return `"${text.replace(/"/g, '""')}"`;
  };
  return rows.map((row) => row.map(cell).join(",")).join("\r\n");
}

/** 95 → "1m 35s", 7_300 → "2h 1m", null → "—". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.round(seconds);
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  if (minutes < 60) return `${minutes}m ${total % 60}s`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours}h ${minutes % 60}m`;
  return `${Math.floor(hours / 24)}d ${hours % 24}h`;
}
