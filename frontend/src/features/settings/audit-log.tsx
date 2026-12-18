"use client";

import { useState } from "react";

import { Button, FormError } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { useAuditEvents, type AuditEvent } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { apiDownload } from "@/lib/api/client";

export function AuditLog() {
  return (
    <RequirePermission permission="audit.read" what="the audit log">
      {(organizationId) => <Events organizationId={organizationId} />}
    </RequirePermission>
  );
}

/** `{"role": {"from": "agent", "to": "client_manager"}}` → "role: agent → client_manager" */
export function describeSummary(summary: AuditEvent["summary"]): string {
  return Object.entries(summary)
    .map(([key, value]) => {
      if (value && typeof value === "object" && "from" in value && "to" in value) {
        return `${key}: ${String(value.from)} → ${String(value.to)}`;
      }
      return `${key}: ${typeof value === "object" ? JSON.stringify(value) : String(value)}`;
    })
    .join(", ");
}

function Events({ organizationId }: { organizationId: string }) {
  const events = useAuditEvents(organizationId);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<unknown>(null);

  async function download() {
    setDownloading(true);
    setDownloadError(null);
    try {
      await apiDownload(
        `/api/v1/organizations/${organizationId}/audit-events/export`,
        "audit-events.csv",
      );
    } catch (error) {
      setDownloadError(error);
    } finally {
      setDownloading(false);
    }
  }

  return (
    <>
      <PageHeader title="Audit log">
        <Button variant="secondary" busy={downloading} onClick={() => void download()}>
          Export CSV
        </Button>
      </PageHeader>
      <FormError error={downloadError} />
      <p className="text-fg-muted mb-4 text-sm">
        Who changed what, newest first. Entries cannot be edited or deleted.
      </p>
      {events.isPending ? (
        <Loading shape="table" columns={4} />
      ) : events.isError ? (
        <QueryError query={events} what="the audit log" />
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-fg-muted border-b">
            <tr>
              <th className="py-2">When</th>
              <th>Action</th>
              <th>Actor</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {events.data.map((event) => (
              <tr key={event.id} className="border-b align-top">
                <td className="py-2 whitespace-nowrap">
                  {new Date(event.occurred_at).toLocaleString()}
                </td>
                <td className="font-mono text-xs">{event.action}</td>
                <td>{event.actor_type}</td>
                <td className="text-fg-secondary break-all">{describeSummary(event.summary)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {events.hasNextPage ? (
        <Button
          variant="secondary"
          className="mt-4"
          busy={events.isFetchingNextPage}
          onClick={() => void events.fetchNextPage()}
        >
          Load older
        </Button>
      ) : null}
    </>
  );
}
