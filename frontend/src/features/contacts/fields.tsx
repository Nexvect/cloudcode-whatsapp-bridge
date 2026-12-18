"use client";

import { useState } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, ErrorSummary, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  type CustomField,
  useArchiveField,
  useContactMutations,
  useCustomFields,
  useTags,
} from "@/features/contacts/api";
import { ContactsNav, EmptyState, TagChip } from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { maxLength, pattern, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { notifySuccess } from "@/components/ui/toaster";

export function TagsAndFields() {
  return (
    <RequirePermission permission="contacts.read" what="contacts">
      {(organizationId) => <Settings organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Settings({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const canManage = can("contacts.manage");
  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader title="Contacts" />
      <ContactsNav current="/contacts/fields/" />
      <TagList organizationId={organizationId} canManage={canManage} />
      <FieldList organizationId={organizationId} canManage={canManage} />
    </div>
  );
}

function TagList({ organizationId, canManage }: { organizationId: string; canManage: boolean }) {
  const tags = useTags(organizationId);
  const { createTag, deleteTag } = useContactMutations(organizationId);
  const confirm = useConfirm();
  const [name, setName] = useState("");
  const v = useFormValidation({
    fields: {
      name: {
        label: "New tag",
        rules: [required("Enter a name for the tag."), maxLength(64)],
      },
    },
    serverError: createTag.error,
  });

  const onSubmit = v.handleSubmit(() =>
    createTag.mutate(
      { name: name.trim() },
      {
        onSuccess: () => {
          setName("");
          v.reset();
        },
      },
    ),
  );

  return (
    <section aria-label="Tags" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">Tags</h2>
      {tags.isPending ? (
        <Loading shape="list" />
      ) : tags.isError ? (
        <QueryError query={tags} what="tags" />
      ) : tags.data.length === 0 ? (
        <EmptyState>No tags yet.</EmptyState>
      ) : (
        <ul className="space-y-1 text-sm">
          {tags.data?.map((tag) => (
            <li key={tag.id} className="flex items-center gap-3">
              <TagChip tag={tag} />
              {canManage ? (
                <Button
                  variant="danger"
                  onClick={async () => {
                    const ok = await confirm({
                      title: `Delete the tag “${tag.name}”?`,
                      description: "It is removed from every contact that has it.",
                      confirmLabel: "Delete tag",
                      tone: "danger",
                    });
                    if (ok) deleteTag.mutate(tag.id);
                  }}
                >
                  Delete
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {canManage ? (
        <form {...v.formProps} onSubmit={onSubmit} className="space-y-3">
          <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
          <div className="flex items-start gap-3">
            <TextField
              label="New tag"
              value={name}
              onChange={(event) => setName(event.target.value)}
              {...v.field("name")}
            />
            <Button type="submit" busy={createTag.isPending} className="mt-6.5">
              Add tag
            </Button>
          </div>
          <FormError error={v.otherError} />
        </form>
      ) : null}
      <FormError error={deleteTag.error} />
    </section>
  );
}

/** "Order count" → "order_count", the key a new field gets unless someone types their own. */
export function keyFromLabel(label: string): string {
  return label
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^[^a-z]+/, "")
    .replace(/_+$/, "")
    .slice(0, 64);
}

const TYPE_LABELS: Record<CustomField["field_type"], string> = {
  text: "Text",
  number: "Number",
  date: "Date",
  boolean: "Yes or no",
};

function FieldList({ organizationId, canManage }: { organizationId: string; canManage: boolean }) {
  const fields = useCustomFields(organizationId);
  const { createField } = useContactMutations(organizationId);
  const archiveField = useArchiveField(organizationId);
  const setArchived = (field: CustomField, archived: boolean, withUndo: boolean) =>
    archiveField.mutate(
      { fieldId: field.id, archived },
      {
        onSuccess: () =>
          notifySuccess(archived ? `Archived ${field.label}` : `Restored ${field.label}`, {
            undo: withUndo ? () => setArchived(field, !archived, false) : undefined,
          }),
      },
    );
  const [label, setLabel] = useState("");
  const [key, setKey] = useState("");
  // The key follows the label until someone types their own.
  const [keyEdited, setKeyEdited] = useState(false);
  const [fieldType, setFieldType] = useState<CustomField["field_type"]>("text");
  const shownKey = keyEdited ? key : keyFromLabel(label);
  const v = useFormValidation({
    fields: {
      label: {
        label: "Label",
        rules: [required("Enter a label people will see."), maxLength(100)],
      },
      key: {
        label: "Key",
        rules: [
          required("Enter a key, like order_count."),
          pattern(
            /^[a-z][a-z0-9_]*$/,
            "Start with a letter and use only lower case letters, digits and _.",
          ),
          maxLength(64),
        ],
      },
    },
    serverError: createField.error,
  });

  const onSubmit = v.handleSubmit(() =>
    createField.mutate(
      { key: shownKey.trim(), label: label.trim(), field_type: fieldType },
      {
        onSuccess: () => {
          setLabel("");
          setKey("");
          setKeyEdited(false);
          v.reset();
        },
      },
    ),
  );

  return (
    <section aria-label="Custom fields" className="border-line space-y-3 rounded border p-4">
      <h2 className="font-medium">Custom fields</h2>
      {fields.isPending ? (
        <Loading shape="list" rows={3} />
      ) : fields.isError ? (
        <QueryError query={fields} what="custom fields" />
      ) : fields.data.length === 0 ? (
        <EmptyState>No custom fields yet.</EmptyState>
      ) : (
        <ul className="space-y-1 text-sm">
          {fields.data?.map((field) => (
            <li key={field.id} className="flex items-center gap-3">
              <span className={field.archived_at ? "text-fg-subtle line-through" : ""}>
                {field.label}
              </span>
              <span className="text-fg-muted font-mono">{field.key}</span>
              <span className="text-fg-muted">{TYPE_LABELS[field.field_type]}</span>
              {canManage ? (
                <Button
                  variant="secondary"
                  onClick={() => setArchived(field, !field.archived_at, true)}
                >
                  {field.archived_at ? "Restore" : "Archive"}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {canManage ? (
        <form {...v.formProps} onSubmit={onSubmit} className="space-y-3">
          <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
          <div className="flex flex-wrap items-start gap-3">
            <TextField
              label="Label"
              placeholder="Order count"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              {...v.field("label")}
            />
            <TextField
              label="Key"
              hint="Used in imports and templates. Can't be changed later."
              value={shownKey}
              onChange={(event) => {
                setKeyEdited(true);
                setKey(event.target.value);
              }}
              {...v.field("key")}
            />
            <SelectField
              label="Type"
              value={fieldType}
              onChange={(event) => setFieldType(event.target.value as CustomField["field_type"])}
            >
              {Object.entries(TYPE_LABELS).map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </SelectField>
            <Button type="submit" busy={createField.isPending} className="mt-6.5">
              Add field
            </Button>
          </div>
          <FormError error={v.otherError} />
        </form>
      ) : null}
    </section>
  );
}
