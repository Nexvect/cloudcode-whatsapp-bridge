"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { SectionCard } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { useConfirm } from "@/components/ui/confirm";
import { Button, ErrorSummary, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { notifySuccess } from "@/components/ui/toaster";
import {
  contactKeys,
  useContact,
  useContactQuickActions,
  useContactMutations,
  useCustomFields,
  useTags,
  type Contact,
  type Phone,
  type Tag,
} from "@/features/contacts/api";
import { ContactsNav, formatDate, STATUS_LABELS, TagChip } from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { email, maxLength, pattern, phone, phoneDigits, required } from "@/lib/forms/rules";
import { useFormValidation, type FieldSpec } from "@/lib/forms/use-form-validation";
import { useUnsavedChanges } from "@/lib/forms/use-unsaved-changes";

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
      <PageHeader title={data.display_name ?? "No name"}>
        <Badge tone={data.status === "active" ? "success" : "neutral"} dot>
          {STATUS_LABELS[data.status]}
        </Badge>
      </PageHeader>
      <ContactsNav current="" />
      {data.status === "merged" && data.merged_into_id ? (
        <p className="border-warning-line bg-warning-subtle text-warning-fg rounded-lg border px-3 py-2 text-sm">
          This contact was merged on {formatDate(data.merged_at)}, so it can&apos;t be changed.{" "}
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
        <SectionCard title="WhatsApp" description="How this contact is known on WhatsApp.">
          <ul className="space-y-1 text-sm">
            {data.identities.map((identity) => (
              <li key={identity.id}>
                {identity.identifier_type === "wa_id" ? "Number" : "Business-scoped ID"}:{" "}
                <span className="font-mono">{identity.identifier_value}</span>
                {identity.profile_name ? ` (${identity.profile_name})` : ""}
              </li>
            ))}
          </ul>
        </SectionCard>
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
  const { updateDetails: update } = useContactQuickActions(organizationId);
  const [name, setName] = useState(contact.display_name ?? "");
  const [emailAddress, setEmailAddress] = useState(contact.email ?? "");
  const dirty =
    canEdit && (name !== (contact.display_name ?? "") || emailAddress !== (contact.email ?? ""));
  useUnsavedChanges(dirty);
  const v = useFormValidation({
    fields: {
      display_name: { label: "Name", rules: [maxLength(200)] },
      email: { label: "Email", rules: [email()] },
    },
    serverError: update.error,
  });
  const archived = contact.status === "archived";
  const setArchived = (archive: boolean, withUndo: boolean) =>
    update.mutate(
      { contactId: contact.id, status: archive ? "archived" : "active" },
      {
        onSuccess: () =>
          notifySuccess(archive ? "Contact archived" : "Contact restored", {
            undo: withUndo ? () => setArchived(!archive, false) : undefined,
          }),
      },
    );

  const onSubmit = v.handleSubmit(() =>
    update.mutate({
      contactId: contact.id,
      display_name: name.trim() || null,
      email: emailAddress.trim() || null,
    }),
  );

  const discard = () => {
    setName(contact.display_name ?? "");
    setEmailAddress(contact.email ?? "");
    v.reset();
  };

  return (
    <SectionCard
      title="Details"
      description={`Added ${formatDate(contact.created_at)}.`}
      actions={
        canEdit ? (
          <Button variant="secondary" size="sm" onClick={() => setArchived(!archived, true)}>
            {archived ? "Restore" : "Archive"}
          </Button>
        ) : null
      }
    >
      <form {...v.formProps} onSubmit={onSubmit} className="space-y-4">
        <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            label="Name"
            value={name}
            disabled={!canEdit}
            onChange={(event) => setName(event.target.value)}
            {...v.field("display_name")}
          />
          <TextField
            label="Email"
            type="email"
            value={emailAddress}
            disabled={!canEdit}
            onChange={(event) => setEmailAddress(event.target.value)}
            {...v.field("email")}
          />
        </div>
        <FormError error={v.otherError} />
        {canEdit ? (
          <div className="flex gap-2">
            <Button type="submit">Save details</Button>
            {dirty ? (
              <Button variant="ghost" onClick={discard}>
                Discard changes
              </Button>
            ) : null}
          </div>
        ) : null}
      </form>
    </SectionCard>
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
  const { addPhone, removePhone } = useContactMutations(organizationId);
  const { updatePhone } = useContactQuickActions(organizationId);
  const confirm = useConfirm();
  const [number, setNumber] = useState("");
  const [label, setLabel] = useState("");
  useUnsavedChanges(canEdit && (number.trim() !== "" || label.trim() !== ""));
  const v = useFormValidation({
    fields: {
      number: {
        label: "New number",
        rules: [required("Enter the phone number to add."), phone()],
      },
      label: { label: "Label", rules: [maxLength(50)] },
    },
    serverError: addPhone.error,
  });

  const onAdd = v.handleSubmit(() =>
    addPhone.mutate(
      {
        contactId: contact.id,
        number: phoneDigits(number),
        label: label.trim() || null,
        is_primary: contact.phones.length === 0,
        opt_in_status: "unknown",
      },
      {
        onSuccess: () => {
          setNumber("");
          setLabel("");
          v.reset();
        },
      },
    ),
  );

  const setBulkAllowed = (item: Phone, allowed: boolean, withUndo: boolean) =>
    updatePhone.mutate(
      { contactId: contact.id, phoneId: item.id, suppressed: !allowed },
      {
        onSuccess: () =>
          notifySuccess(
            allowed
              ? `Bulk messages allowed to ${item.e164}`
              : `Bulk messages stopped to ${item.e164}`,
            { undo: withUndo ? () => setBulkAllowed(item, !allowed, false) : undefined },
          ),
      },
    );

  const remove = async (item: Phone) => {
    const ok = await confirm({
      title: `Remove ${item.e164} from this contact?`,
      description: item.is_primary
        ? "It's the primary number, so messages will go to another number if there is one."
        : "You can add it again later.",
      confirmLabel: "Remove number",
      tone: "danger",
    });
    if (ok) removePhone.mutate({ contactId: contact.id, phoneId: item.id });
  };

  return (
    <SectionCard title="Phone numbers" description="Messages go to the primary number.">
      <div className="space-y-4">
        {contact.phones.length === 0 ? (
          <p className="text-fg-muted text-sm">No numbers yet.</p>
        ) : (
          <ul className="divide-line-subtle divide-y text-sm">
            {contact.phones.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-3 py-3 first:pt-0">
                <span className="font-mono">{item.e164}</span>
                {item.label ? <span className="text-fg-muted">{item.label}</span> : null}
                {item.is_primary ? <Badge tone="info">Primary</Badge> : null}
                {item.suppressed_at ? <Badge tone="danger">No bulk messages</Badge> : null}
                {canEdit ? (
                  <div className="ml-auto flex flex-wrap items-end gap-2">
                    <SelectField
                      label="Opt-in"
                      className="w-40"
                      value={item.opt_in_status}
                      onChange={(event) =>
                        updatePhone.mutate({
                          contactId: contact.id,
                          phoneId: item.id,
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
                    {!item.is_primary ? (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() =>
                          updatePhone.mutate({
                            contactId: contact.id,
                            phoneId: item.id,
                            is_primary: true,
                          })
                        }
                      >
                        Make primary
                      </Button>
                    ) : null}
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setBulkAllowed(item, Boolean(item.suppressed_at), true)}
                    >
                      {item.suppressed_at ? "Allow bulk messages" : "Stop bulk messages"}
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      busy={removePhone.isPending && removePhone.variables?.phoneId === item.id}
                      onClick={() => void remove(item)}
                    >
                      Remove
                    </Button>
                  </div>
                ) : (
                  <span className="text-fg-muted">{OPT_IN_LABELS[item.opt_in_status]}</span>
                )}
              </li>
            ))}
          </ul>
        )}
        <FormError error={removePhone.error} />
        {canEdit ? (
          <form
            {...v.formProps}
            onSubmit={onAdd}
            aria-label="Add a number"
            className="border-line-subtle space-y-3 border-t pt-4"
          >
            <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
            <div className="flex flex-wrap items-start gap-3">
              <TextField
                label="New number"
                type="tel"
                inputMode="tel"
                placeholder="+92 300 1234567"
                hint="Include the country code."
                className="min-w-56 flex-1"
                value={number}
                onChange={(event) => setNumber(event.target.value)}
                {...v.field("number")}
              />
              <TextField
                label="Label"
                placeholder="Work"
                hint="Optional."
                className="w-40"
                value={label}
                onChange={(event) => setLabel(event.target.value)}
                {...v.field("label")}
              />
            </div>
            <FormError error={v.otherError} />
            <Button type="submit" variant="secondary" busy={addPhone.isPending}>
              Add number
            </Button>
          </form>
        ) : null}
      </div>
    </SectionCard>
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
  const queryClient = useQueryClient();
  const { setTags } = useContactQuickActions(organizationId);
  const current = new Set(contact.tags.map((tag) => tag.id));

  // Read the newest tags from the cache, so quick clicks and Undo build on each other.
  const latestTags = () =>
    queryClient.getQueryData<Contact>(contactKeys.one(organizationId, contact.id))?.tags ??
    contact.tags;

  const change = (tag: Tag, add: boolean, withUndo: boolean) => {
    const others = latestTags().filter((existing) => existing.id !== tag.id);
    setTags.mutate(
      { contactId: contact.id, tags: add ? [...others, tag] : others },
      {
        onSuccess: () => {
          if (!add && withUndo)
            notifySuccess(`Removed the tag ${tag.name}`, {
              undo: () => change(tag, true, false),
            });
        },
      },
    );
  };

  return (
    <SectionCard title="Tags" description={canEdit ? "Changes save straight away." : undefined}>
      {canEdit ? (
        <fieldset className="flex flex-wrap gap-x-5 gap-y-2">
          <legend className="sr-only">Tags on this contact</legend>
          {tags.data?.map((tag) => (
            <Checkbox
              key={tag.id}
              label={tag.name}
              checked={current.has(tag.id)}
              onChange={() => change(tag, !current.has(tag.id), true)}
            />
          ))}
          {tags.data?.length === 0 ? (
            <span className="text-fg-muted text-sm">
              No tags yet.{" "}
              <Link className="underline" href="/contacts/fields/">
                Create one
              </Link>
            </span>
          ) : null}
        </fieldset>
      ) : contact.tags.length > 0 ? (
        <div className="flex flex-wrap gap-1">
          {contact.tags.map((tag) => (
            <TagChip key={tag.id} tag={tag} />
          ))}
        </div>
      ) : (
        <p className="text-fg-muted text-sm">No tags.</p>
      )}
    </SectionCard>
  );
}

const NUMBER = /^-?\d+(\.\d+)?$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;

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
  const dirty =
    canEdit &&
    active.some((field) => (values[field.key] ?? "") !== (contact.custom_fields[field.key] ?? ""));
  useUnsavedChanges(dirty);

  const specs: Record<string, FieldSpec> = Object.fromEntries(
    active.map((field) => [
      field.key,
      {
        label: field.label,
        serverKeys: [`values.${field.key}`],
        rules:
          field.field_type === "number"
            ? [pattern(NUMBER, `${field.label} must be a number, like 42 or 3.5.`)]
            : field.field_type === "date"
              ? [pattern(DATE, `${field.label} must be a date.`)]
              : [maxLength(1000)],
      },
    ]),
  );
  const v = useFormValidation({ fields: specs, serverError: setCustomFields.error });

  if (active.length === 0) return null;

  const onSubmit = v.handleSubmit(() => {
    // An empty box clears the value.
    const body = Object.fromEntries(
      active.map((field) => [field.key, values[field.key]?.trim() || null]),
    );
    setCustomFields.mutate({ contactId: contact.id, values: body });
  });

  const set = (key: string, value: string) => setValues({ ...values, [key]: value });

  return (
    <SectionCard title="Custom fields" description="Leave a box empty to clear it.">
      <form {...v.formProps} onSubmit={onSubmit} className="space-y-4">
        <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
        <div className="grid gap-4 sm:grid-cols-2">
          {active.map((field) =>
            field.field_type === "boolean" ? (
              <SelectField
                key={field.id}
                label={field.label}
                disabled={!canEdit}
                value={values[field.key] ?? ""}
                onChange={(event) => set(field.key, event.target.value)}
                {...v.field(field.key)}
              >
                <option value="">Not set</option>
                <option value="true">Yes</option>
                <option value="false">No</option>
              </SelectField>
            ) : (
              <TextField
                key={field.id}
                label={field.label}
                type={field.field_type === "date" ? "date" : "text"}
                inputMode={field.field_type === "number" ? "decimal" : undefined}
                disabled={!canEdit}
                value={values[field.key] ?? ""}
                onChange={(event) => set(field.key, event.target.value)}
                {...v.field(field.key)}
              />
            ),
          )}
        </div>
        <FormError error={v.otherError} />
        {canEdit ? (
          <div className="flex gap-2">
            <Button type="submit" busy={setCustomFields.isPending}>
              Save fields
            </Button>
            {dirty ? (
              <Button
                variant="ghost"
                onClick={() => {
                  setValues(contact.custom_fields);
                  v.reset();
                }}
              >
                Discard changes
              </Button>
            ) : null}
          </div>
        ) : null}
      </form>
    </SectionCard>
  );
}
