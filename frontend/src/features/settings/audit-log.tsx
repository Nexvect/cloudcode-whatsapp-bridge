"use client";

import { Button, FormError } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { useAuditEvents, type AuditEvent } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";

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
  return (
    <>
      <PageHeader title="Audit log" />
      <p className="mb-4 text-sm text-gray-600">
        Who changed what, newest first. Entries cannot be edited or deleted.
      </p>
      {events.isPending ? (
        <Loading />
      ) : events.isError ? (
        <FormError error={events.error} />
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="border-b text-gray-500">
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
                <td className="break-all text-gray-700">{describeSummary(event.summary)}</td>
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
