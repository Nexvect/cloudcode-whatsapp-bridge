"use client";

import { useState, type FormEvent } from "react";

import { SectionCard } from "@/components/ui/card";
import { ErrorSummary, FormError, TextField } from "@/components/ui/form";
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
import { maxLength, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { useUnsavedChanges } from "@/lib/forms/use-unsaved-changes";
import { knownTimeZone, timeZones } from "@/lib/time-zones";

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
  const [dirty, setDirty] = useState(false);
  const editable = can("organization.update");
  useUnsavedChanges(dirty);
  const v = useFormValidation({
    fields: {
      name: {
        label: "Name",
        rules: [required("Enter the organization's name."), maxLength(200)],
      },
      timezone: {
        label: "Time zone",
        rules: [
          required("Choose a time zone, like Asia/Karachi."),
          (value) =>
            knownTimeZone(value) ? null : "Choose a time zone from the list, like Asia/Karachi.",
        ],
      },
    },
    serverError: update.error,
  });

  function values(form: HTMLFormElement) {
    const data = new FormData(form);
    return { name: String(data.get("name")), timezone: String(data.get("timezone")) };
  }

  function onInput(event: FormEvent<HTMLFormElement>) {
    const current = values(event.currentTarget);
    setDirty(current.name !== organization.name || current.timezone !== organization.timezone);
  }

  // The form starts afresh with the saved values when the server answers (see `key`).
  const onSubmit = v.handleSubmit((_, event) =>
    update.mutate(values(event.currentTarget), {
      onSuccess: () => {
        setDirty(false);
        toast.success("Saved.");
      },
    }),
  );

  return (
    <form {...v.formProps} className="max-w-2xl" onSubmit={onSubmit} onInput={onInput}>
      <SectionCard title="Details">
        <div className="max-w-md space-y-4">
          <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
          <TextField
            label="Name"
            defaultValue={organization.name}
            disabled={!editable}
            {...v.field("name")}
          />
          <TextField
            label="Time zone"
            defaultValue={organization.timezone}
            disabled={!editable}
            list={`${v.idFor("timezone")}-options`}
            autoComplete="off"
            hint="Start typing a city, like Karachi or London. Used for business hours and reports."
            {...v.field("timezone")}
          />
          <datalist id={`${v.idFor("timezone")}-options`}>
            {timeZones().map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
          <FormError error={v.otherError} />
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
            setDirty(false);
            v.reset({ form: true });
          }}
        />
      ) : (
        <p className="text-fg-muted mt-4 text-sm">Only admins can change these settings.</p>
      )}
    </form>
  );
}
