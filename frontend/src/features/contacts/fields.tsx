"use client";

import { useState, type FormEvent } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useContactMutations,
  useCustomFields,
  useTags,
  type CustomField,
} from "@/features/contacts/api";
import { ContactsNav, EmptyState, TagChip } from "@/features/contacts/shared";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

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

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    createTag.mutate({ name: name.trim() }, { onSuccess: () => setName("") });
  };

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
        <form onSubmit={onSubmit} className="flex items-end gap-3">
          <TextField
            label="New tag"
            required
            maxLength={64}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <Button type="submit" busy={createTag.isPending}>
            Add tag
          </Button>
        </form>
      ) : null}
      <FormError error={createTag.error ?? deleteTag.error} />
    </section>
  );
}

const TYPE_LABELS: Record<CustomField["field_type"], string> = {
  text: "Text",
  number: "Number",
  date: "Date",
  boolean: "Yes or no",
};

function FieldList({ organizationId, canManage }: { organizationId: string; canManage: boolean }) {
  const fields = useCustomFields(organizationId);
  const { createField, archiveField } = useContactMutations(organizationId);
  const [label, setLabel] = useState("");
  const [key, setKey] = useState("");
  const [fieldType, setFieldType] = useState<CustomField["field_type"]>("text");

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    createField.mutate(
      { key: key.trim(), label: label.trim(), field_type: fieldType },
      {
        onSuccess: () => {
          setLabel("");
          setKey("");
        },
      },
    );
  };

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
                  onClick={() =>
                    archiveField.mutate({ fieldId: field.id, archived: !field.archived_at })
                  }
                >
                  {field.archived_at ? "Restore" : "Archive"}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {canManage ? (
        <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
          <TextField
            label="Label"
            required
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          />
          <TextField
            label="Key"
            required
            pattern="[a-z][a-z0-9_]*"
            hint="Lower case letters, digits and _. Cannot be changed later."
            value={key}
            onChange={(event) => setKey(event.target.value)}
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
          <Button type="submit" busy={createField.isPending}>
            Add field
          </Button>
        </form>
      ) : null}
      <FormError error={createField.error ?? archiveField.error} />
    </section>
  );
}
