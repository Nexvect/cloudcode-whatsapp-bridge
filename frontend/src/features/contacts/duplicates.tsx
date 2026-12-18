"use client";

import Link from "next/link";
import { useState } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, Notice } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useContactMutations,
  useDuplicates,
  type ContactSummary,
  type DuplicateGroup,
} from "@/features/contacts/api";
import { ContactsNav, EmptyState, formatDate } from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

export function Duplicates() {
  return (
    <RequirePermission permission="contacts.read" what="contacts">
      {(organizationId) => <DuplicateGroups organizationId={organizationId} />}
    </RequirePermission>
  );
}

function DuplicateGroups({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const groups = useDuplicates(organizationId);
  const { merge } = useContactMutations(organizationId);

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Contacts" />
      <ContactsNav current="/contacts/duplicates/" />
      <p className="text-fg-muted text-sm">
        These contacts share a phone number or an email address. Merging keeps one contact and moves
        the other&apos;s numbers, WhatsApp chats, tags and empty fields onto it. A merge cannot be
        undone.
      </p>
      <FormError error={merge.error} />
      {merge.isSuccess ? (
        <Notice>
          Merged. {merge.data.moved_phones} numbers and {merge.data.moved_identities} WhatsApp
          identities moved. Conversations follow shortly.
        </Notice>
      ) : null}
      {groups.isPending ? (
        <Loading shape="list" />
      ) : groups.isError ? (
        <QueryError query={groups} what="duplicates" />
      ) : groups.data.length === 0 ? (
        <EmptyState>No likely duplicates found.</EmptyState>
      ) : (
        groups.data.map((group) => (
          <Group
            key={`${group.reason}:${group.value}`}
            group={group}
            canMerge={can("contacts.manage")}
            busy={merge.isPending}
            onMerge={(keepId, mergeId) => merge.mutate({ keepId, mergeId })}
          />
        ))
      )}
    </div>
  );
}

export function Group({
  group,
  canMerge,
  busy,
  onMerge,
}: {
  group: DuplicateGroup;
  canMerge: boolean;
  busy: boolean;
  onMerge: (keepId: string, mergeId: string) => void;
}) {
  // The oldest contact is kept by default; people can pick another.
  const [keepId, setKeepId] = useState(group.contacts[0]?.id ?? "");
  const confirm = useConfirm();
  const others = group.contacts.filter((contact) => contact.id !== keepId);

  return (
    <section
      aria-label={`Same ${group.reason} ${group.value}`}
      className="border-line space-y-3 rounded border p-4"
    >
      <h2 className="font-medium">
        Same {group.reason === "phone" ? "phone number" : "email"}:{" "}
        <span className="font-mono">{group.value}</span>
      </h2>
      <ul className="space-y-1 text-sm">
        {group.contacts.map((contact) => (
          <ContactRow
            key={contact.id}
            contact={contact}
            canMerge={canMerge}
            kept={contact.id === keepId}
            onKeep={() => setKeepId(contact.id)}
            groupKey={`${group.reason}:${group.value}`}
          />
        ))}
      </ul>
      {canMerge
        ? others.map((other) => (
            <Button
              key={other.id}
              variant="secondary"
              busy={busy}
              onClick={async () => {
                const name = other.display_name ?? "this contact";
                const ok = await confirm({
                  title: `Merge ${name} into the kept contact?`,
                  description: "This cannot be undone.",
                  confirmLabel: "Merge contacts",
                  tone: "danger",
                });
                if (ok) onMerge(keepId, other.id);
              }}
            >
              Merge {other.display_name ?? "No name"} into the kept contact
            </Button>
          ))
        : null}
    </section>
  );
}

function ContactRow({
  contact,
  canMerge,
  kept,
  onKeep,
  groupKey,
}: {
  contact: ContactSummary;
  canMerge: boolean;
  kept: boolean;
  onKeep: () => void;
  groupKey: string;
}) {
  return (
    <li className="flex items-center gap-3">
      {canMerge ? (
        <label className="flex items-center gap-1">
          <input type="radio" name={`keep-${groupKey}`} checked={kept} onChange={onKeep} />
          Keep
        </label>
      ) : null}
      <Link className="text-link hover:underline" href={`/contacts/view/?id=${contact.id}`}>
        {contact.display_name ?? "No name"}
      </Link>
      <span className="text-fg-muted">{contact.email ?? ""}</span>
      <span className="text-fg-muted">added {formatDate(contact.created_at)}</span>
    </li>
  );
}
