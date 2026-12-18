"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Button, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useContact,
  useContactMutations,
  useCustomFields,
  useTags,
  type Contact,
  type Phone,
} from "@/features/contacts/api";
import { ContactsNav, formatDate, STATUS_LABELS, TagChip } from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

export function ContactDetail({ contactId }: { contactId: string | null }) {
  return (
    <RequirePermission permission="contacts.read" what="contacts">
      {(organizationId) =>
        contactId ? (
          <Detail organizationId={organizationId} contactId={contactId} />
        ) : (
          <p className="text-sm">
            No contact chosen. <Link href="/contacts/">Back to contacts</Link>
          </p>
        )
      }
    </RequirePermission>
  );
}

function Detail({ organizationId, contactId }: { organizationId: string; contactId: string }) {
  const { can } = useAuth();
  const contact = useContact(organizationId, contactId);
  if (contact.isPending) return <Loading shape="detail" />;
  if (contact.isError) return <QueryError query={contact} what="this contact" />;
  const data = contact.data;
  // A merged contact stays readable for history but can no longer be changed.
  const canEdit = can("contacts.manage") && data.status !== "merged";

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader title={data.display_name ?? "No name"} />
      <ContactsNav current="" />
      {data.status === "merged" && data.merged_into_id ? (
        <p className="bg-warning-subtle text-warning-fg rounded px-3 py-2 text-sm">
          This contact was merged on {formatDate(data.merged_at)}.{" "}
          <Link className="underline" href={`/contacts/view/?id=${data.merged_into_id}`}>
            Open the contact it was merged into
          </Link>
        </p>
      ) : null}
      <Details organizationId={organizationId} contact={data} canEdit={canEdit} />
      <Phones organizationId={organizationId} contact={data} canEdit={canEdit} />
      <Tags organizationId={organizationId} contact={data} canEdit={canEdit} />
      <CustomFields organizationId={organizationId} contact={data} canEdit={canEdit} />
      {data.identities.length > 0 ? (
        <section className="border-line space-y-2 rounded border p-4">
          <h2 className="font-medium">WhatsApp</h2>
          <ul className="text-sm">
            {data.identities.map((identity) => (
              <li key={identity.id}>
                {identity.identifier_type === "wa_id" ? "Number" : "Business-scoped ID"}:{" "}
                <span className="font-mono">{identity.identifier_value}</span>
                {identity.profile_name ? ` (${identity.profile_name})` : ""}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function Details({
  organizationId,
  contact,
  canEdit,
}: {
  organizationId: string;
  contact: Contact;
  canEdit: boolean;
}) {
  const { update } = useContactMutations(organizationId);
  const [name, setName] = useState(contact.display_name ?? "");
  const [email, setEmail] = useState(contact.email ?? "");

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    update.mutate({
      contactId: contact.id,
      display_name: name.trim() || null,
      email: email.trim() || null,
    });
  };

  return (
    <section aria-label="Details" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">Details</h2>
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
        <TextField
          label="Name"
          value={name}
          disabled={!canEdit}
          onChange={(event) => setName(event.target.value)}
        />
        <TextField
          label="Email"
          type="email"
          value={email}
          disabled={!canEdit}
          onChange={(event) => setEmail(event.target.value)}
        />
        {canEdit ? (
          <Button type="submit" busy={update.isPending}>
            Save
          </Button>
        ) : null}
      </form>
      <p className="text-fg-muted text-sm">
        Status: {STATUS_LABELS[contact.status]} · Added {formatDate(contact.created_at)}
      </p>
      {canEdit ? (
        <Button
          variant="secondary"
          busy={update.isPending}
          onClick={() =>
            update.mutate({
              contactId: contact.id,
              status: contact.status === "archived" ? "active" : "archived",
            })
          }
        >
          {contact.status === "archived" ? "Restore" : "Archive"}
        </Button>
      ) : null}
      <FormError error={update.error} />
    </section>
  );
}

const OPT_IN_LABELS: Record<Phone["opt_in_status"], string> = {
  unknown: "Opt-in unknown",
  opted_in: "Opted in",
  opted_out: "Opted out",
};

function Phones({
  organizationId,
  contact,
  canEdit,
}: {
  organizationId: string;
  contact: Contact;
  canEdit: boolean;
}) {
  const { addPhone, updatePhone, removePhone } = useContactMutations(organizationId);
  const [number, setNumber] = useState("");
  const [label, setLabel] = useState("");

  const onAdd = (event: FormEvent) => {
    event.preventDefault();
    addPhone.mutate(
      {
        contactId: contact.id,
        number: number.trim(),
        label: label.trim() || null,
        is_primary: contact.phones.length === 0,
        opt_in_status: "unknown",
      },
      {
        onSuccess: () => {
          setNumber("");
          setLabel("");
        },
      },
    );
  };

  return (
    <section aria-label="Phone numbers" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">Phone numbers</h2>
      <ul className="divide-line-subtle divide-y text-sm">
        {contact.phones.map((phone) => (
          <li key={phone.id} className="flex flex-wrap items-center gap-3 py-2">
            <span className="font-mono">{phone.e164}</span>
            {phone.label ? <span className="text-fg-muted">{phone.label}</span> : null}
            {phone.is_primary ? (
              <span className="bg-muted rounded px-2 py-0.5 text-xs">Primary</span>
            ) : null}
            {phone.suppressed_at ? (
              <span className="bg-danger-subtle text-danger-fg rounded px-2 py-0.5 text-xs">
                No bulk messages
              </span>
            ) : null}
            {canEdit ? (
              <>
                <SelectField
                  label="Opt-in"
                  value={phone.opt_in_status}
                  onChange={(event) =>
                    updatePhone.mutate({
                      contactId: contact.id,
                      phoneId: phone.id,
                      opt_in_status: event.target.value as Phone["opt_in_status"],
                    })
                  }
                >
                  {Object.entries(OPT_IN_LABELS).map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </SelectField>
                {!phone.is_primary ? (
                  <Button
                    variant="secondary"
                    onClick={() =>
                      updatePhone.mutate({
                        contactId: contact.id,
                        phoneId: phone.id,
                        is_primary: true,
                      })
                    }
                  >
                    Make primary
                  </Button>
                ) : null}
                <Button
                  variant="secondary"
                  onClick={() =>
                    updatePhone.mutate({
                      contactId: contact.id,
                      phoneId: phone.id,
                      suppressed: !phone.suppressed_at,
                    })
                  }
                >
                  {phone.suppressed_at ? "Allow bulk messages" : "Stop bulk messages"}
                </Button>
                <Button
                  variant="danger"
                  onClick={() => removePhone.mutate({ contactId: contact.id, phoneId: phone.id })}
                >
                  Remove
                </Button>
              </>
            ) : (
              <span className="text-fg-muted">{OPT_IN_LABELS[phone.opt_in_status]}</span>
            )}
          </li>
        ))}
      </ul>
      {canEdit ? (
        <form onSubmit={onAdd} className="flex flex-wrap items-end gap-3">
          <TextField
            label="New number"
            placeholder="+923001234567"
            required
            value={number}
            onChange={(event) => setNumber(event.target.value)}
          />
          <TextField
            label="Label"
            placeholder="Work"
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          />
          <Button type="submit" busy={addPhone.isPending}>
            Add number
          </Button>
        </form>
      ) : null}
      <FormError error={addPhone.error ?? updatePhone.error ?? removePhone.error} />
    </section>
  );
}

function Tags({
  organizationId,
  contact,
  canEdit,
}: {
  organizationId: string;
  contact: Contact;
  canEdit: boolean;
}) {
  const tags = useTags(organizationId);
  const { setTags } = useContactMutations(organizationId);
  const current = new Set(contact.tags.map((tag) => tag.id));

  const toggle = (tagId: string) => {
    const next = new Set(current);
    if (next.has(tagId)) next.delete(tagId);
    else next.add(tagId);
    setTags.mutate({ contactId: contact.id, tagIds: [...next] });
  };

  return (
    <section aria-label="Tags" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">Tags</h2>
      {canEdit ? (
        <div className="flex flex-wrap gap-3 text-sm">
          {tags.data?.map((tag) => (
            <label key={tag.id} className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={current.has(tag.id)}
                disabled={setTags.isPending}
                onChange={() => toggle(tag.id)}
              />
              {tag.name}
            </label>
          ))}
          {tags.data?.length === 0 ? (
            <span className="text-fg-muted">
              No tags yet. <Link href="/contacts/fields/">Create one</Link>
            </span>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-wrap gap-1">
          {contact.tags.map((tag) => (
            <TagChip key={tag.id} tag={tag} />
          ))}
        </div>
      )}
      <FormError error={setTags.error} />
    </section>
  );
}

function CustomFields({
  organizationId,
  contact,
  canEdit,
}: {
  organizationId: string;
  contact: Contact;
  canEdit: boolean;
}) {
  const fields = useCustomFields(organizationId);
  const { setCustomFields } = useContactMutations(organizationId);
  const [values, setValues] = useState<Record<string, string>>(contact.custom_fields);
  const active = fields.data?.filter((field) => field.archived_at === null) ?? [];
  if (active.length === 0) return null;

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    // An empty box clears the value.
    const body = Object.fromEntries(
      active.map((field) => [field.key, values[field.key]?.trim() || null]),
    );
    setCustomFields.mutate({ contactId: contact.id, values: body });
  };

  const inputType = { text: "text", number: "number", date: "date", boolean: "text" } as const;

  return (
    <section aria-label="Custom fields" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">Custom fields</h2>
      <form onSubmit={onSubmit} className="grid grid-cols-2 gap-3">
        {active.map((field) => (
          <TextField
            key={field.id}
            label={field.label}
            type={inputType[field.field_type]}
            hint={field.field_type === "boolean" ? "true or false" : undefined}
            disabled={!canEdit}
            value={values[field.key] ?? ""}
            onChange={(event) => setValues({ ...values, [field.key]: event.target.value })}
          />
        ))}
        {canEdit ? (
          <div className="col-span-2">
            <Button type="submit" busy={setCustomFields.isPending}>
              Save fields
            </Button>
          </div>
        ) : null}
      </form>
      <FormError error={setCustomFields.error} />
    </section>
  );
}
