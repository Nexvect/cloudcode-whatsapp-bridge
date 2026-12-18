"use client";

import { useState, type FormEvent } from "react";

import { Button, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { useOrganizationDetails, useUpdateOrganization } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";

export function OrganizationSettings() {
  return (
    <RequirePermission permission="organization.read" what="organization settings">
      {(organizationId) => <OrganizationForm organizationId={organizationId} />}
    </RequirePermission>
  );
}

function OrganizationForm({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const details = useOrganizationDetails(organizationId);
  const update = useUpdateOrganization(organizationId);
  const [saved, setSaved] = useState(false);
  const editable = can("organization.update");

  if (details.isPending) return <Loading />;
  if (details.isError) return <QueryError query={details} what="organization details" />;

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSaved(false);
    update.mutate(
      { name: String(form.get("name")), timezone: String(form.get("timezone")) },
      { onSuccess: () => setSaved(true) },
    );
  }

  const organization = details.data;
  return (
    <>
      <PageHeader title="Organization" />
      {/* `key` resets the uncontrolled inputs when fresh data arrives. */}
      <form key={organization.updated_at} className="max-w-md space-y-4" onSubmit={onSubmit}>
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
        <FormError error={update.error} />
        {saved ? <Notice>Saved.</Notice> : null}
        {editable ? (
          <Button type="submit" busy={update.isPending}>
            Save changes
          </Button>
        ) : (
          <p className="text-fg-muted text-sm">Only admins can change these settings.</p>
        )}
      </form>
    </>
  );
}
