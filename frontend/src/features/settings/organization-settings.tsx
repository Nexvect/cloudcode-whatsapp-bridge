"use client";

import { useRef, useState, type FormEvent } from "react";

import { SectionCard } from "@/components/ui/card";
import { TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { SaveBar } from "@/components/ui/save-bar";
import { toast } from "@/components/ui/toaster";
import {
  useOrganizationDetails,
  useUpdateOrganization,
  type Organization,
} from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

export function OrganizationSettings() {
  return (
    <RequirePermission permission="organization.read" what="organization settings">
      {(organizationId) => <OrganizationPage organizationId={organizationId} />}
    </RequirePermission>
  );
}

function OrganizationPage({ organizationId }: { organizationId: string }) {
  const details = useOrganizationDetails(organizationId);

  if (details.isPending) return <Loading shape="form" rows={4} />;
  if (details.isError) return <QueryError query={details} what="organization details" />;

  return (
    <>
      <PageHeader
        title="Organization"
        description="The name your team sees, and the time zone for business hours and reports."
      />
      {/* `key` starts the form afresh when saved data comes back from the server. */}
      <OrganizationForm
        key={details.data.updated_at}
        organizationId={organizationId}
        organization={details.data}
      />
    </>
  );
}

function OrganizationForm({
  organizationId,
  organization,
}: {
  organizationId: string;
  organization: Organization;
}) {
  const { can } = useAuth();
  const update = useUpdateOrganization(organizationId);
  const formRef = useRef<HTMLFormElement>(null);
  const [dirty, setDirty] = useState(false);
  const editable = can("organization.update");

  function values(form: HTMLFormElement) {
    const data = new FormData(form);
    return { name: String(data.get("name")), timezone: String(data.get("timezone")) };
  }

  function onInput() {
    if (!formRef.current) return;
    const current = values(formRef.current);
    setDirty(current.name !== organization.name || current.timezone !== organization.timezone);
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // The form starts afresh with the saved values when the server answers (see `key`).
    update.mutate(values(event.currentTarget), { onSuccess: () => toast.success("Saved.") });
  }

  return (
    <form ref={formRef} className="max-w-2xl" onSubmit={onSubmit} onInput={onInput}>
      <SectionCard title="Details">
        <div className="max-w-md space-y-4">
          <TextField
            label="Name"
            name="name"
            defaultValue={organization.name}
            disabled={!editable}
            required
            maxLength={200}
          />
          <TextField
            label="Time zone"
            name="timezone"
            defaultValue={organization.timezone}
            disabled={!editable}
            required
            hint="IANA name, for example Asia/Karachi. Used for business hours and reports."
          />
          <TextField
            label="Slug"
            name="slug"
            defaultValue={organization.slug}
            disabled
            hint="Cannot be changed."
          />
        </div>
      </SectionCard>
      {editable ? (
        <SaveBar
          dirty={dirty}
          busy={update.isPending}
          onDiscard={() => {
            formRef.current?.reset();
            setDirty(false);
          }}
        />
      ) : (
        <p className="text-fg-muted mt-4 text-sm">Only admins can change these settings.</p>
      )}
    </form>
  );
}
