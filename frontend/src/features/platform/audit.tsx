"use client";

/** Platform staff: search the audit trail across organizations and export it as CSV. */
import { useState, type FormEvent } from "react";

import { Button, FormError, TextField } from "@/components/ui/form";
import { Loading, PageHeader, PermissionDenied } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { describeSummary } from "@/features/settings/audit-log";
import { auditQuery, usePlatformAudit } from "@/features/platform/api";
import { apiDownload } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { hasPlatformPermission } from "@/lib/auth/permissions";

const EMPTY = { organization_id: "", action: "", entity_type: "", since: "", until: "" };

export function PlatformAudit() {
  const { me } = useAuth();
  if (!hasPlatformPermission(me, "platform.audit.read")) {
    return <PermissionDenied what="the platform audit trail" />;
  }
  return <Search />;
}

/** Date inputs give "2026-12-01"; the API wants a full time. */
function toApiFields(fields: typeof EMPTY): Record<string, string> {
  return {
    ...fields,
    since: fields.since ? new Date(`${fields.since}T00:00:00`).toISOString() : "",
    until: fields.until ? new Date(`${fields.until}T23:59:59`).toISOString() : "",
  };
}

function Search() {
  const [draft, setDraft] = useState(EMPTY);
  const [query, setQuery] = useState(auditQuery(toApiFields(EMPTY)));
  const [downloadError, setDownloadError] = useState<unknown>(null);
  const [downloading, setDownloading] = useState(false);
  const events = usePlatformAudit(query);

  const field = (name: keyof typeof EMPTY) => ({
    value: draft[name],
    onChange: (event: { target: { value: string } }) =>
      setDraft({ ...draft, [name]: event.target.value }),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setQuery(auditQuery(toApiFields(draft)));
  }

  async function download() {
    setDownloading(true);
    setDownloadError(null);
    try {
      const params = new URLSearchParams(query);
      params.delete("limit");
      await apiDownload(`/api/v1/platform/audit-events/export?${params}`, "audit-events.csv");
    } catch (error) {
      setDownloadError(error);
    } finally {
      setDownloading(false);
    }
  }

  return (
    <>
      <PageHeader title="Platform audit" />
      <form onSubmit={submit} className="mb-4 flex flex-wrap items-end gap-3">
        <TextField label="Organization ID" {...field("organization_id")} />
        <TextField label="Action (prefix*)" placeholder="support_access.*" {...field("action")} />
        <TextField label="Entity type" {...field("entity_type")} />
        <TextField label="From" type="date" {...field("since")} />
        <TextField label="To" type="date" {...field("until")} />
        <Button type="submit">Search</Button>
        <Button
          type="button"
          variant="secondary"
          busy={downloading}
          onClick={() => void download()}
        >
          Export CSV
        </Button>
      </form>
      <FormError error={downloadError} />
      {events.isPending ? (
        <Loading shape="table" columns={5} />
      ) : events.isError ? (
        <QueryError query={events} what="the audit log" />
      ) : events.data.items.length === 0 ? (
        <p className="text-fg-muted text-sm">Nothing matches.</p>
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-fg-muted border-b">
            <tr>
              <th className="py-2">When</th>
              <th>Organization</th>
              <th>Action</th>
              <th>Actor</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {events.data.items.map((event) => (
              <tr key={event.id} className="border-b align-top">
                <td className="py-2 whitespace-nowrap">
                  {new Date(event.occurred_at).toLocaleString()}
                </td>
                <td className="font-mono text-xs">{event.organization_id ?? "platform"}</td>
                <td className="font-mono text-xs">{event.action}</td>
                <td>{event.actor_type}</td>
                <td className="text-fg-secondary break-all">{describeSummary(event.summary)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="text-fg-muted mt-2 text-xs">Shows the newest 100. Export gives up to 10,000.</p>
    </>
  );
}
