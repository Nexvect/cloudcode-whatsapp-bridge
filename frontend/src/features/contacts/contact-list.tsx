"use client";

import { Download, Search, SearchX, Tag as TagIcon, UserPlus, Users, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/components/ui/cn";
import { buttonClasses } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Menu, MenuGroup, MenuItem } from "@/components/ui/menu";
import { toast } from "@/components/ui/toaster";
import {
  Button,
  ErrorSummary,
  FormError,
  Notice,
  SelectField,
  TextField,
} from "@/components/ui/form";
import { PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  type ContactFilters,
  contactQuery,
  type ContactStatus,
  type ContactSummary,
  type ExportJob,
  useBulkTag,
  useContactMutations,
  useContacts,
  useExportMutations,
  useExports,
  useTags,
} from "@/features/contacts/api";
import { SkeletonTableRows, Table, TD, TH, THead, TR } from "@/components/ui/table";
import { ContactsNav, formatDate, STATUS_LABELS, TagChip } from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { email, maxLength, phone, phoneDigits } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { usePrefetch } from "@/lib/query/prefetch";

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
  const [adding, setAdding] = useState(false);
  // Cursors of the pages before this one, so "Previous" can go back.
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const after = cursors[cursors.length - 1] ?? null;
  const contacts = useContacts(organizationId, filters, after);
  const tags = useTags(organizationId);
  const bulkTag = useBulkTag(organizationId);
  const prefetch = usePrefetch();
  const narrowed = Boolean(filters.q || filters.tagId);
  // Selection is per page: moving page or changing filters clears it.
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const rows = contacts.data?.items ?? [];
  const selectedRows = rows.filter((contact) => selected.has(contact.id));

  const applyFilters = (next: ContactFilters) => {
    setFilters(next);
    setCursors([null]);
    setSelected(new Set());
  };

  const toggle = (contact: ContactSummary) => {
    const next = new Set(selected);
    if (next.has(contact.id)) next.delete(contact.id);
    else next.add(contact.id);
    setSelected(next);
  };

  const changeTag = (tagId: string, mode: "add" | "remove") => {
    const tag = tags.data?.find((candidate) => candidate.id === tagId);
    if (!tag || selectedRows.length === 0) return;
    const count = selectedRows.length;
    bulkTag.mutate(
      { contacts: selectedRows, tag, mode },
      {
        onSuccess: () =>
          toast.success(
            `${mode === "add" ? "Added" : "Removed"} “${tag.name}” ${mode === "add" ? "to" : "from"} ${count} ${count === 1 ? "contact" : "contacts"}.`,
          ),
      },
    );
    setSelected(new Set());
  };

  const onSearch = (event: FormEvent) => {
    event.preventDefault();
    applyFilters({ ...filters, q: search.trim() || undefined });
  };

  const clearFilters = () => {
    setSearch("");
    applyFilters({ status: filters.status });
  };

  return (
    <div className="max-w-6xl space-y-6">
      <PageHeader title="Contacts" description="Everyone who has messaged you, or that you added.">
        {canManage ? (
          <Button onClick={() => setAdding(true)}>
            <UserPlus aria-hidden="true" />
            Add contact
          </Button>
        ) : null}
      </PageHeader>
      <ContactsNav current="/contacts/" />

      <form
        onSubmit={onSearch}
        role="search"
        aria-label="Contacts"
        className="flex flex-wrap items-end gap-3"
      >
        <TextField
          label="Search"
          type="search"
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
        <Button type="submit" variant="secondary">
          <Search aria-hidden="true" />
          Search
        </Button>
      </form>

      {canManage && selectedRows.length > 0 ? (
        <SelectionBar
          count={selectedRows.length}
          tags={tags.data ?? []}
          onAdd={(tagId) => changeTag(tagId, "add")}
          onRemove={(tagId) => changeTag(tagId, "remove")}
          onClear={() => setSelected(new Set())}
        />
      ) : null}

      {contacts.isError ? (
        <QueryError query={contacts} what="contacts" />
      ) : contacts.data && contacts.data.items.length === 0 ? (
        narrowed ? (
          <EmptyState
            icon={SearchX}
            title="No contacts match."
            action={
              <Button variant="secondary" onClick={clearFilters}>
                Clear search and tag
              </Button>
            }
          >
            Try another name or number, or a different tag.
          </EmptyState>
        ) : (
          <EmptyState
            icon={Users}
            title="No contacts yet."
            action={
              canManage ? (
                <Button variant="secondary" onClick={() => setAdding(true)}>
                  Add a contact
                </Button>
              ) : undefined
            }
          >
            Contacts appear here when customers message you, or when you add or import them.
          </EmptyState>
        )
      ) : (
        <Table aria-busy={contacts.isPending || undefined}>
          <caption className="sr-only">Contacts</caption>
          <THead>
            <tr>
              {canManage ? (
                <TH scope="col" className="w-10">
                  <SelectAll
                    total={rows.length}
                    selected={selectedRows.length}
                    onChange={(all) =>
                      setSelected(all ? new Set(rows.map((contact) => contact.id)) : new Set())
                    }
                  />
                </TH>
              ) : null}
              <TH scope="col">Name</TH>
              <TH scope="col">Phone</TH>
              <TH scope="col" className="hidden md:table-cell">
                Email
              </TH>
              <TH scope="col">Tags</TH>
              <TH scope="col" className="hidden sm:table-cell">
                Status
              </TH>
            </tr>
          </THead>
          <tbody>
            {contacts.isPending ? (
              <SkeletonTableRows columns={canManage ? 6 : 5} />
            ) : (
              contacts.data.items.map((contact) => (
                <TR
                  key={contact.id}
                  aria-selected={canManage ? selected.has(contact.id) : undefined}
                  className={cn(selected.has(contact.id) && "bg-info-subtle/50")}
                >
                  {canManage ? (
                    <TD className="w-10">
                      <input
                        type="checkbox"
                        className="size-4 cursor-pointer rounded"
                        aria-label={`Select ${contact.display_name ?? contact.primary_phone ?? "contact"}`}
                        checked={selected.has(contact.id)}
                        onChange={() => toggle(contact)}
                      />
                    </TD>
                  ) : null}
                  <TD>
                    <span className="flex items-center gap-2.5">
                      <Avatar
                        name={contact.display_name ?? contact.primary_phone ?? "?"}
                        size="sm"
                      />
                      <Link
                        href={`/contacts/view/?id=${contact.id}`}
                        className="text-fg font-medium hover:underline"
                        {...prefetch(contactQuery(organizationId, contact.id))}
                      >
                        {contact.display_name ?? "No name"}
                      </Link>
                    </span>
                  </TD>
                  <TD className="text-fg-secondary font-mono text-xs tabular-nums">
                    {contact.primary_phone ?? ""}
                  </TD>
                  <TD className="text-fg-secondary hidden md:table-cell">{contact.email ?? ""}</TD>
                  <TD>
                    <div className="flex flex-wrap gap-1">
                      {contact.tags.map((tag) => (
                        <TagChip key={tag.id} tag={tag} />
                      ))}
                    </div>
                  </TD>
                  <TD className="hidden sm:table-cell">
                    <Badge tone={contact.status === "active" ? "success" : "neutral"} dot>
                      {STATUS_LABELS[contact.status]}
                    </Badge>
                  </TD>
                </TR>
              ))
            )}
          </tbody>
        </Table>
      )}

      {cursors.length > 1 || contacts.data?.next_cursor ? (
        <nav aria-label="Pages" className="flex justify-end gap-2">
          <Button
            variant="secondary"
            disabled={cursors.length === 1}
            onClick={() => {
              setCursors(cursors.slice(0, -1));
              setSelected(new Set());
            }}
          >
            Previous
          </Button>
          <Button
            variant="secondary"
            disabled={!contacts.data?.next_cursor}
            onClick={() => {
              setCursors([...cursors, contacts.data?.next_cursor ?? null]);
              setSelected(new Set());
            }}
          >
            Next
          </Button>
        </nav>
      ) : null}

      {canManage ? (
        <Dialog open={adding} onOpenChange={setAdding} title="Add a contact">
          <NewContact organizationId={organizationId} />
        </Dialog>
      ) : null}
      {canManage ? <Exports organizationId={organizationId} filters={filters} /> : null}
    </div>
  );
}

function NewContact({ organizationId }: { organizationId: string }) {
  const { create } = useContactMutations(organizationId);
  const [name, setName] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");
  const [emailAddress, setEmailAddress] = useState("");
  const v = useFormValidation({
    fields: {
      display_name: { label: "Name", rules: [maxLength(200)] },
      phone: { label: "Phone", rules: [phone()], serverKeys: ["phones.0.number", "phones"] },
      email: { label: "Email", rules: [email()] },
    },
    serverError: create.error,
  });

  const onSubmit = v.handleSubmit(() => {
    const number = phoneDigits(phoneNumber);
    create.mutate(
      {
        display_name: name.trim() || null,
        email: emailAddress.trim() || null,
        phones: number ? [{ number, is_primary: true, opt_in_status: "unknown" }] : [],
        tag_ids: [],
        custom_fields: {},
      },
      {
        onSuccess: () => {
          setName("");
          setPhoneNumber("");
          setEmailAddress("");
          v.reset();
        },
      },
    );
  });

  return (
    <div className="space-y-3">
      <form {...v.formProps} onSubmit={onSubmit} aria-label="Add a contact" className="space-y-3">
        <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
        <TextField
          label="Name"
          autoComplete="off"
          value={name}
          onChange={(event) => setName(event.target.value)}
          {...v.field("display_name")}
        />
        <TextField
          label="Phone"
          type="tel"
          inputMode="tel"
          placeholder="+92 300 1234567"
          hint="Include the country code. Spaces and dashes are fine."
          value={phoneNumber}
          onChange={(event) => setPhoneNumber(event.target.value)}
          {...v.field("phone")}
        />
        <TextField
          label="Email"
          type="email"
          value={emailAddress}
          onChange={(event) => setEmailAddress(event.target.value)}
          {...v.field("email")}
        />
        <FormError error={v.otherError} />
        <Button type="submit" busy={create.isPending}>
          Add contact
        </Button>
      </form>
      {create.isSuccess ? (
        <Notice>
          Added.{" "}
          <Link className="underline" href={`/contacts/view/?id=${create.data.id}`}>
            Open the contact
          </Link>
        </Notice>
      ) : null}
    </div>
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
    <section
      aria-label="Exports"
      className="border-line bg-surface space-y-3 rounded-xl border p-5 shadow-xs"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-fg text-sm font-semibold">Export to CSV</h2>
          <p className="text-fg-muted mt-0.5 text-sm">
            Exports the contacts that match the filters above. Files are kept for one day.
          </p>
        </div>
        <Button
          variant="secondary"
          busy={request.isPending}
          onClick={() => request.mutate(filters)}
        >
          <Download aria-hidden="true" />
          Export these contacts
        </Button>
      </div>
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

/** The header checkbox: ticks every row on this page; shows a dash when only some are ticked. */
function SelectAll({
  total,
  selected,
  onChange,
}: {
  total: number;
  selected: number;
  onChange: (all: boolean) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = selected > 0 && selected < total;
  }, [selected, total]);
  return (
    <input
      ref={ref}
      type="checkbox"
      className="size-4 cursor-pointer rounded"
      aria-label="Select all contacts on this page"
      disabled={total === 0}
      checked={total > 0 && selected === total}
      onChange={(event) => onChange(event.target.checked)}
    />
  );
}

function SelectionBar({
  count,
  tags,
  onAdd,
  onRemove,
  onClear,
}: {
  count: number;
  tags: { id: string; name: string }[];
  onAdd: (tagId: string) => void;
  onRemove: (tagId: string) => void;
  onClear: () => void;
}) {
  return (
    <div
      role="region"
      aria-label="Selected contacts"
      className="border-info-line bg-info-subtle flex flex-wrap items-center gap-2 rounded-xl border px-3 py-2"
    >
      <p className="text-info-fg mr-auto text-sm font-medium" aria-live="polite">
        {count} selected
      </p>
      {tags.length === 0 ? (
        <p className="text-fg-muted text-sm">
          <Link href="/contacts/fields/" className="text-link underline">
            Create a tag
          </Link>{" "}
          to tag contacts.
        </p>
      ) : (
        <>
          <Menu
            trigger={
              <button type="button" className={buttonClasses({ variant: "secondary", size: "sm" })}>
                <TagIcon aria-hidden="true" />
                Add tag
              </button>
            }
          >
            <MenuGroup label="Add tag">
              {tags.map((tag) => (
                <MenuItem key={tag.id} onClick={() => onAdd(tag.id)}>
                  {tag.name}
                </MenuItem>
              ))}
            </MenuGroup>
          </Menu>
          <Menu
            trigger={
              <button type="button" className={buttonClasses({ variant: "ghost", size: "sm" })}>
                Remove tag
              </button>
            }
          >
            <MenuGroup label="Remove tag">
              {tags.map((tag) => (
                <MenuItem key={tag.id} onClick={() => onRemove(tag.id)}>
                  {tag.name}
                </MenuItem>
              ))}
            </MenuGroup>
          </Menu>
        </>
      )}
      <button
        type="button"
        aria-label="Clear selection"
        className={buttonClasses({ variant: "ghost", size: "icon-sm" })}
        onClick={onClear}
      >
        <X aria-hidden="true" />
      </button>
    </div>
  );
}
