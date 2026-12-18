"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Button, FormError, Notice, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useContactMutations,
  useContacts,
  useExportMutations,
  useExports,
  useTags,
  type ContactFilters,
  type ContactStatus,
  type ExportJob,
} from "@/features/contacts/api";
import {
  ContactsNav,
  EmptyState,
  formatDate,
  STATUS_LABELS,
  TagChip,
} from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

export function ContactList() {
  return (
    <RequirePermission permission="contacts.read" what="contacts">
      {(organizationId) => <Contacts organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Contacts({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const canManage = can("contacts.manage");
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState<ContactFilters>({ status: "active" });
  // Cursors of the pages before this one, so "Previous" can go back.
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const after = cursors[cursors.length - 1] ?? null;
  const contacts = useContacts(organizationId, filters, after);
  const tags = useTags(organizationId);

  const applyFilters = (next: ContactFilters) => {
    setFilters(next);
    setCursors([null]);
  };

  const onSearch = (event: FormEvent) => {
    event.preventDefault();
    applyFilters({ ...filters, q: search.trim() || undefined });
  };

  return (
    <div className="max-w-6xl space-y-6">
      <PageHeader title="Contacts" />
      <ContactsNav current="/contacts/" />

      <form onSubmit={onSearch} className="flex flex-wrap items-end gap-3">
        <TextField
          label="Search"
          placeholder="Name, email or phone"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          className="min-w-64 flex-1"
        />
        <SelectField
          label="Tag"
          value={filters.tagId ?? ""}
          onChange={(event) => applyFilters({ ...filters, tagId: event.target.value || undefined })}
        >
          <option value="">Any tag</option>
          {tags.data?.map((tag) => (
            <option key={tag.id} value={tag.id}>
              {tag.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          label="Status"
          value={filters.status ?? ""}
          onChange={(event) =>
            applyFilters({
              ...filters,
              status: (event.target.value || undefined) as ContactStatus | undefined,
            })
          }
        >
          <option value="">Active and archived</option>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </SelectField>
        <Button type="submit">Search</Button>
      </form>

      {contacts.isPending ? (
        <Loading />
      ) : contacts.isError ? (
        <QueryError query={contacts} what="contacts" />
      ) : contacts.data.items.length === 0 ? (
        <EmptyState>No contacts match.</EmptyState>
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="border-line text-fg-muted border-b">
            <tr>
              <th className="py-2 font-medium">Name</th>
              <th className="py-2 font-medium">Phone</th>
              <th className="py-2 font-medium">Email</th>
              <th className="py-2 font-medium">Tags</th>
              <th className="py-2 font-medium">Status</th>
            </tr>
          </thead>
          <tbody>
            {contacts.data.items.map((contact) => (
              <tr key={contact.id} className="border-line-subtle border-b">
                <td className="py-2">
                  <Link
                    href={`/contacts/view/?id=${contact.id}`}
                    className="text-link font-medium hover:underline"
                  >
                    {contact.display_name ?? "No name"}
                  </Link>
                </td>
                <td className="py-2 font-mono">{contact.primary_phone ?? ""}</td>
                <td className="py-2">{contact.email ?? ""}</td>
                <td className="py-2">
                  <div className="flex flex-wrap gap-1">
                    {contact.tags.map((tag) => (
                      <TagChip key={tag.id} tag={tag} />
                    ))}
                  </div>
                </td>
                <td className="py-2">{STATUS_LABELS[contact.status]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div className="flex gap-2">
        <Button
          variant="secondary"
          disabled={cursors.length === 1}
          onClick={() => setCursors(cursors.slice(0, -1))}
        >
          Previous
        </Button>
        <Button
          variant="secondary"
          disabled={!contacts.data?.next_cursor}
          onClick={() => setCursors([...cursors, contacts.data?.next_cursor ?? null])}
        >
          Next
        </Button>
      </div>

      {canManage ? <NewContact organizationId={organizationId} /> : null}
      {canManage ? <Exports organizationId={organizationId} filters={filters} /> : null}
    </div>
  );
}

function NewContact({ organizationId }: { organizationId: string }) {
  const { create } = useContactMutations(organizationId);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(
      {
        display_name: name.trim() || null,
        email: email.trim() || null,
        phones: phone.trim()
          ? [{ number: phone.trim(), is_primary: true, opt_in_status: "unknown" }]
          : [],
        tag_ids: [],
        custom_fields: {},
      },
      {
        onSuccess: () => {
          setName("");
          setPhone("");
          setEmail("");
        },
      },
    );
  };

  return (
    <section aria-label="Add a contact" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">Add a contact</h2>
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
        <TextField label="Name" value={name} onChange={(event) => setName(event.target.value)} />
        <TextField
          label="Phone"
          placeholder="+923001234567"
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
        />
        <TextField
          label="Email"
          type="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Button type="submit" busy={create.isPending}>
          Add contact
        </Button>
      </form>
      <FormError error={create.error} />
      {create.isSuccess ? (
        <Notice>
          Added.{" "}
          <Link className="underline" href={`/contacts/view/?id=${create.data.id}`}>
            Open the contact
          </Link>
        </Notice>
      ) : null}
    </section>
  );
}

const EXPORT_STATE: Record<ExportJob["state"], string> = {
  queued: "Waiting",
  running: "Preparing",
  completed: "Ready",
  failed: "Failed",
  expired: "Expired",
};

function Exports({ organizationId, filters }: { organizationId: string; filters: ContactFilters }) {
  const exports = useExports(organizationId);
  const { request, downloadUrl } = useExportMutations(organizationId);

  const download = (exportId: string) =>
    downloadUrl.mutate(exportId, {
      // The link works for a few minutes; open it straight away.
      onSuccess: (link) => window.open(link.url, "_blank", "noopener"),
    });

  return (
    <section aria-label="Exports" className="border-line space-y-3 rounded border p-4">
      <div className="flex items-center justify-between">
        <h2 className="font-medium">Export to CSV</h2>
        <Button
          variant="secondary"
          busy={request.isPending}
          onClick={() => request.mutate(filters)}
        >
          Export these contacts
        </Button>
      </div>
      <p className="text-fg-muted text-sm">
        Exports the contacts that match the filters above. Files are kept for one day.
      </p>
      <FormError error={request.error ?? downloadUrl.error ?? exports.error} />
      {exports.data && exports.data.items.length > 0 ? (
        <ul className="divide-line-subtle divide-y text-sm">
          {exports.data.items.map((job) => (
            <li key={job.id} className="flex items-center justify-between py-2">
              <span>
                {formatDate(job.snapshot_at)} · {EXPORT_STATE[job.state]}
                {job.row_count !== null && job.row_count !== undefined
                  ? ` · ${job.row_count} contacts`
                  : ""}
              </span>
              {job.state === "completed" ? (
                <Button variant="secondary" onClick={() => download(job.id)}>
                  Download
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
