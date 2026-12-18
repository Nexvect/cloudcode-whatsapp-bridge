import {
  keepPreviousData,
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { apiFetch, type Schemas } from "@/lib/api/client";
import { useOptimisticMutation } from "@/lib/query/optimistic";

export type ContactSummary = Schemas["ContactSummary"];
export type Contact = Schemas["ContactRead"];
export type Phone = Schemas["PhoneRead"];
export type Tag = Schemas["TagRead"];
export type CustomField = Schemas["CustomFieldRead"];
export type DuplicateGroup = Schemas["DuplicateGroup"];
export type ImportJob = Schemas["ImportRead"];
export type ImportUploaded = Schemas["ImportUploaded"];
export type ImportMapping = Schemas["ImportMapping"];
export type PreviewRow = Schemas["PreviewRow"];
export type ImportRowError = Schemas["ImportRowErrorRead"];
export type ExportJob = Schemas["ExportRead"];
export type ContactStatus = ContactSummary["status"];

type Page<T> = { items: T[]; next_cursor?: string | null };

export type ContactFilters = { q?: string; tagId?: string; status?: ContactStatus };

const base = (organizationId: string) => `/api/v1/organizations/${organizationId}`;

export const contactKeys = {
  all: (id: string) => [id, "contacts"] as const,
  list: (id: string, filters: ContactFilters, after: string | null) =>
    [id, "contacts", "list", filters, after] as const,
  one: (id: string, contactId: string) => [id, "contacts", "one", contactId] as const,
  duplicates: (id: string) => [id, "contacts", "duplicates"] as const,
  tags: (id: string) => [id, "contacts", "tags"] as const,
  fields: (id: string) => [id, "contacts", "fields"] as const,
  imports: (id: string) => [id, "contacts", "imports"] as const,
  importJob: (id: string, importId: string) => [id, "contacts", "imports", importId] as const,
  importErrors: (id: string, importId: string) =>
    [id, "contacts", "imports", importId, "errors"] as const,
  exports: (id: string) => [id, "contacts", "exports"] as const,
};

/** Build `?a=1&b=2`, leaving out empty values. */
export function queryString(params: Record<string, string | number | boolean | undefined | null>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export function useContacts(organizationId: string, filters: ContactFilters, after: string | null) {
  return useQuery({
    queryKey: contactKeys.list(organizationId, filters, after),
    queryFn: () =>
      apiFetch<Page<ContactSummary>>(
        `${base(organizationId)}/contacts${queryString({
          q: filters.q,
          tag_id: filters.tagId,
          status: filters.status,
          after,
        })}`,
      ),
    placeholderData: keepPreviousData,
  });
}

/** One contact. Shared by the detail page and by links that prefetch it. */
export const contactQuery = (organizationId: string, contactId: string) =>
  queryOptions({
    queryKey: contactKeys.one(organizationId, contactId),
    queryFn: () => apiFetch<Contact>(`${base(organizationId)}/contacts/${contactId}`),
  });

export function useContact(organizationId: string, contactId: string) {
  return useQuery(contactQuery(organizationId, contactId));
}

export function useDuplicates(organizationId: string) {
  return useQuery({
    queryKey: contactKeys.duplicates(organizationId),
    queryFn: () => apiFetch<DuplicateGroup[]>(`${base(organizationId)}/contact-duplicates`),
  });
}

export function useTags(organizationId: string) {
  return useQuery({
    queryKey: contactKeys.tags(organizationId),
    queryFn: () => apiFetch<Tag[]>(`${base(organizationId)}/contact-tags`),
  });
}

export function useCustomFields(organizationId: string) {
  return useQuery({
    queryKey: contactKeys.fields(organizationId),
    queryFn: () =>
      apiFetch<CustomField[]>(`${base(organizationId)}/contact-fields?include_archived=true`),
  });
}

const RUNNING_IMPORT = new Set<ImportJob["state"]>(["queued", "running"]);
const RUNNING_EXPORT = new Set<ExportJob["state"]>(["queued", "running"]);

export function useImports(organizationId: string) {
  return useQuery({
    queryKey: contactKeys.imports(organizationId),
    queryFn: () => apiFetch<Page<ImportJob>>(`${base(organizationId)}/contact-imports`),
    refetchInterval: (query) =>
      query.state.data?.items.some((job) => RUNNING_IMPORT.has(job.state)) ? 2000 : false,
  });
}

export function useImportJob(organizationId: string, importId: string | null) {
  return useQuery({
    queryKey: contactKeys.importJob(organizationId, importId ?? ""),
    queryFn: () => apiFetch<ImportJob>(`${base(organizationId)}/contact-imports/${importId}`),
    enabled: importId !== null,
    // While the file is being imported in the background, check every 2 seconds.
    refetchInterval: (query) =>
      query.state.data && RUNNING_IMPORT.has(query.state.data.state) ? 2000 : false,
  });
}

export function useImportErrors(organizationId: string, importId: string, enabled: boolean) {
  return useQuery({
    queryKey: contactKeys.importErrors(organizationId, importId),
    queryFn: () =>
      apiFetch<Page<ImportRowError>>(
        `${base(organizationId)}/contact-imports/${importId}/errors?limit=100`,
      ),
    enabled,
  });
}

export function useExports(organizationId: string) {
  return useQuery({
    queryKey: contactKeys.exports(organizationId),
    queryFn: () => apiFetch<Page<ExportJob>>(`${base(organizationId)}/contact-exports?limit=10`),
    refetchInterval: (query) =>
      query.state.data?.items.some((job) => RUNNING_EXPORT.has(job.state)) ? 2000 : false,
  });
}

export function useContactMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: contactKeys.all(organizationId) });
  const url = base(organizationId);
  const contactUrl = (contactId: string) => `${url}/contacts/${contactId}`;
  return {
    create: useMutation({
      mutationFn: (body: Schemas["ContactCreate"]) =>
        apiFetch<Contact>(`${url}/contacts`, { method: "POST", json: body }),
      onSettled: refresh,
    }),
    merge: useMutation({
      mutationFn: ({ keepId, mergeId }: { keepId: string; mergeId: string }) =>
        apiFetch<Schemas["MergeResult"]>(`${contactUrl(keepId)}/merge`, {
          method: "POST",
          json: { merge_contact_id: mergeId },
        }),
      onSettled: refresh,
    }),
    addPhone: useMutation({
      mutationFn: ({ contactId, ...body }: Schemas["PhoneCreate"] & { contactId: string }) =>
        apiFetch<Contact>(`${contactUrl(contactId)}/phones`, { method: "POST", json: body }),
      onSettled: refresh,
    }),
    removePhone: useMutation({
      mutationFn: ({ contactId, phoneId }: { contactId: string; phoneId: string }) =>
        apiFetch<void>(`${contactUrl(contactId)}/phones/${phoneId}`, { method: "DELETE" }),
      onSettled: refresh,
    }),
    setCustomFields: useMutation({
      mutationFn: ({
        contactId,
        values,
      }: {
        contactId: string;
        values: Record<string, string | null>;
      }) =>
        apiFetch<Contact>(`${contactUrl(contactId)}/custom-fields`, {
          method: "PUT",
          json: { values },
        }),
      onSettled: refresh,
    }),
    createTag: useMutation({
      mutationFn: (body: Schemas["TagCreate"]) =>
        apiFetch<Tag>(`${url}/contact-tags`, { method: "POST", json: body }),
      onSettled: refresh,
    }),
    deleteTag: useMutation({
      mutationFn: (tagId: string) =>
        apiFetch<void>(`${url}/contact-tags/${tagId}`, { method: "DELETE" }),
      onSettled: refresh,
    }),
    createField: useMutation({
      mutationFn: (body: Schemas["CustomFieldCreate"]) =>
        apiFetch<CustomField>(`${url}/contact-fields`, { method: "POST", json: body }),
      onSettled: refresh,
    }),
  };
}

export type BulkTagChange = {
  /** The selected contacts as the list shows them (their current tags are kept). */
  contacts: ContactSummary[];
  tag: Tag;
  mode: "add" | "remove";
};

/** The tag ids a contact should end up with after adding or removing one tag. */
export function nextTagIds(contact: ContactSummary, tagId: string, mode: "add" | "remove") {
  const ids = contact.tags.map((tag) => tag.id).filter((id) => id !== tagId);
  return mode === "add" ? [...ids, tagId] : ids;
}

/** Page of contacts with one tag added to or removed from the given contacts. */
export function patchTagsInPage(
  page: Page<ContactSummary>,
  ids: Set<string>,
  tag: Tag,
  mode: "add" | "remove",
): Page<ContactSummary> {
  return {
    ...page,
    items: page.items.map((contact) => {
      if (!ids.has(contact.id)) return contact;
      const others = contact.tags.filter((existing) => existing.id !== tag.id);
      return { ...contact, tags: mode === "add" ? [...others, tag] : others };
    }),
  };
}

/**
 * Adds or removes one tag on many contacts. The API sets tags one contact at a time, so this
 * sends one request per contact (in order) while the list shows the result at once (pattern B).
 * If any request fails, the list goes back and refetches, so it shows what the server kept.
 */
export function useBulkTag(organizationId: string) {
  return useOptimisticMutation({
    mutationKey: [organizationId, "contacts", "bulk-tag"],
    scope: `${organizationId}-contact-tags`,
    errorTitle: "Could not change tags on every contact",
    mutationFn: async ({ contacts, tag, mode }: BulkTagChange) => {
      for (const contact of contacts) {
        await apiFetch<Contact>(`${base(organizationId)}/contacts/${contact.id}/tags`, {
          method: "PUT",
          json: { tag_ids: nextTagIds(contact, tag.id, mode) },
        });
      }
      return contacts.length;
    },
    changes: ({ contacts, tag, mode }) => {
      const ids = new Set(contacts.map((contact) => contact.id));
      return [
        {
          queryKey: [organizationId, "contacts", "list"],
          update: (data) =>
            data ? patchTagsInPage(data as Page<ContactSummary>, ids, tag, mode) : data,
        },
      ];
    },
    invalidate: () => [contactKeys.all(organizationId)],
  });
}

export function useImportMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: contactKeys.imports(organizationId) });
  const url = `${base(organizationId)}/contact-imports`;
  return {
    upload: useMutation({
      mutationFn: ({ file, allowDuplicate }: { file: File; allowDuplicate: boolean }) =>
        apiFetch<ImportUploaded>(
          `${url}${queryString({ filename: file.name, allow_duplicate: allowDuplicate || undefined })}`,
          { method: "POST", raw: file, contentType: "text/csv" },
        ),
      onSettled: refresh,
    }),
    preview: useMutation({
      mutationFn: ({ importId, mapping }: { importId: string; mapping: ImportMapping }) =>
        apiFetch<Schemas["ImportPreview"]>(`${url}/${importId}/preview`, {
          method: "POST",
          json: mapping,
        }),
    }),
    start: useMutation({
      mutationFn: ({ importId, mapping }: { importId: string; mapping: ImportMapping }) =>
        apiFetch<ImportJob>(`${url}/${importId}/start`, { method: "POST", json: mapping }),
      onSettled: refresh,
    }),
    cancel: useMutation({
      mutationFn: (importId: string) =>
        apiFetch<ImportJob>(`${url}/${importId}/cancel`, { method: "POST" }),
      onSettled: refresh,
    }),
  };
}

export function useExportMutations(organizationId: string) {
  const queryClient = useQueryClient();
  const url = `${base(organizationId)}/contact-exports`;
  return {
    request: useMutation({
      mutationFn: (filters: ContactFilters) =>
        apiFetch<ExportJob>(url, {
          method: "POST",
          json: { filters: { q: filters.q, tag_id: filters.tagId, status: filters.status } },
        }),
      onSettled: () =>
        queryClient.invalidateQueries({ queryKey: contactKeys.exports(organizationId) }),
    }),
    downloadUrl: useMutation({
      mutationFn: (exportId: string) =>
        apiFetch<Schemas["DownloadLink"]>(`${url}/${exportId}/download-url`),
    }),
  };
}

/**
 * Archives or restores a custom field at once in the list (pattern B), with an error toast and
 * the old state back if the server says no.
 */
export function useArchiveField(organizationId: string) {
  return useOptimisticMutation({
    mutationKey: [organizationId, "contacts", "fields", "archive"],
    errorTitle: "Couldn't change the field",
    mutationFn: ({ fieldId, archived }: { fieldId: string; archived: boolean }) =>
      apiFetch<CustomField>(`${base(organizationId)}/contact-fields/${fieldId}`, {
        method: "PATCH",
        json: { archived },
      }),
    changes: ({ fieldId, archived }) => [
      {
        queryKey: contactKeys.fields(organizationId),
        update: (data) =>
          Array.isArray(data)
            ? (data as CustomField[]).map((field) =>
                field.id === fieldId
                  ? { ...field, archived_at: archived ? new Date().toISOString() : null }
                  : field,
              )
            : data,
      },
    ],
  });
}

/** A contact (detail) with a change applied, or the data untouched when it isn't one. */
function patchOne(data: unknown, change: (contact: Contact) => Contact): unknown {
  return data ? change(data as Contact) : data;
}

/** A list page with one contact's summary changed. */
function patchInPages(
  data: unknown,
  contactId: string,
  change: (contact: ContactSummary) => ContactSummary,
): unknown {
  if (!data) return data;
  const page = data as Page<ContactSummary>;
  return {
    ...page,
    items: page.items.map((contact) => (contact.id === contactId ? change(contact) : contact)),
  };
}

/** The contact with one phone number's settings changed, as the server would answer. */
export function applyPhoneChange(
  contact: Contact,
  phoneId: string,
  change: Schemas["PhoneUpdate"],
  now = new Date().toISOString(),
): Contact {
  const phones = contact.phones.map((phone) => {
    if (phone.id !== phoneId) {
      return change.is_primary ? { ...phone, is_primary: false } : phone;
    }
    const next = { ...phone };
    if (change.is_primary) next.is_primary = true;
    if (change.label !== undefined) next.label = change.label;
    if (change.opt_in_status) {
      next.opt_in_status = change.opt_in_status;
      next.opt_in_changed_at = now;
    }
    if (change.suppressed !== undefined && change.suppressed !== null) {
      next.suppressed_at = change.suppressed ? now : null;
      next.suppression_reason = change.suppressed ? (change.suppression_reason ?? null) : null;
    }
    return next;
  });
  const primary = phones.find((phone) => phone.is_primary);
  return { ...contact, phones, primary_phone: primary?.e164 ?? contact.primary_phone };
}

type PhoneChange = Schemas["PhoneUpdate"] & { contactId: string; phoneId: string };
type TagsChange = { contactId: string; tags: Tag[] };
type DetailsChange = Schemas["ContactUpdate"] & { contactId: string };

/**
 * Contact changes that are easy to put back, so the page shows them at once and rolls back with
 * an error toast if the server says no (pattern B). Merging, adding and removing numbers stay
 * in `useContactMutations`, because they can't be cleanly undone.
 */
export function useContactQuickActions(organizationId: string) {
  const url = base(organizationId);
  const one = (contactId: string) => contactKeys.one(organizationId, contactId);
  const lists = [organizationId, "contacts", "list"] as const;
  // Quick changes run one after another, so fast clicks reach the server in the order made.
  const scope = `${organizationId}-contact-quick`;
  const refresh = (contactId: string) => [one(contactId), lists];

  return {
    setTags: useOptimisticMutation({
      mutationKey: [organizationId, "contacts", "tags"],
      scope,
      errorTitle: "Couldn't change the tags",
      mutationFn: ({ contactId, tags }: TagsChange) =>
        apiFetch<Contact>(`${url}/contacts/${contactId}/tags`, {
          method: "PUT",
          json: { tag_ids: tags.map((tag) => tag.id) },
        }),
      changes: ({ contactId, tags }) => [
        { queryKey: one(contactId), update: (data) => patchOne(data, (c) => ({ ...c, tags })) },
        {
          queryKey: lists,
          update: (data) => patchInPages(data, contactId, (c) => ({ ...c, tags })),
        },
      ],
      invalidate: ({ contactId }) => refresh(contactId),
    }),
    updateDetails: useOptimisticMutation({
      mutationKey: [organizationId, "contacts", "details"],
      scope,
      errorTitle: "Couldn't save the contact",
      mutationFn: ({ contactId, ...body }: DetailsChange) =>
        apiFetch<Contact>(`${url}/contacts/${contactId}`, { method: "PATCH", json: body }),
      changes: ({ contactId, ...body }) => {
        const change = <T extends ContactSummary | Contact>(contact: T): T => ({
          ...contact,
          ...(body.display_name !== undefined ? { display_name: body.display_name } : {}),
          ...(body.email !== undefined ? { email: body.email } : {}),
          ...(body.status ? { status: body.status } : {}),
        });
        return [
          { queryKey: one(contactId), update: (data) => patchOne(data, change) },
          { queryKey: lists, update: (data) => patchInPages(data, contactId, change) },
        ];
      },
      invalidate: ({ contactId }) => refresh(contactId),
    }),
    updatePhone: useOptimisticMutation({
      mutationKey: [organizationId, "contacts", "phone"],
      scope,
      errorTitle: "Couldn't change the number",
      mutationFn: ({ contactId, phoneId, ...body }: PhoneChange) =>
        apiFetch<Contact>(`${url}/contacts/${contactId}/phones/${phoneId}`, {
          method: "PATCH",
          json: body,
        }),
      changes: ({ contactId, phoneId, ...body }) => [
        {
          queryKey: one(contactId),
          update: (data) => patchOne(data, (c) => applyPhoneChange(c, phoneId, body)),
        },
      ],
      invalidate: ({ contactId }) => refresh(contactId),
    }),
  };
}
