"use client";

/**
 * Platform admins: list organizations, create one, invite its first Client Admin.
 * Health, kill switches and support access are on the Operations page.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button, ErrorSummary, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading, PageHeader, PermissionDenied } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { apiFetch, type OrganizationRead, type Schemas } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { hasPlatformPermission } from "@/lib/auth/permissions";
import { email as emailRule, maxLength, minLength, pattern, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { timeZoneRule, timeZones } from "@/lib/time-zones";

const KEY = ["platform", "organizations"] as const;

export function PlatformOrganizations() {
  const { me } = useAuth();
  if (!hasPlatformPermission(me, "platform.organizations.read")) {
    return <PermissionDenied what="the organization list" />;
  }
  return <Organizations canManage={hasPlatformPermission(me, "platform.organizations.manage")} />;
}

function Organizations({ canManage }: { canManage: boolean }) {
  const organizations = useQuery({
    queryKey: KEY,
    queryFn: () => apiFetch<Schemas["Page_OrganizationRead_"]>("/api/v1/organizations?limit=200"),
  });
  return (
    <>
      <PageHeader title="Organizations" />
      {canManage ? <CreateOrganization /> : null}
      {organizations.isPending ? (
        <Loading shape="table" columns={5} />
      ) : organizations.isError ? (
        <QueryError query={organizations} what="organizations" />
      ) : (
        <ul className="border-line divide-y rounded border">
          {organizations.data.items.map((organization) => (
            <OrganizationRow
              key={organization.id}
              organization={organization}
              canManage={canManage}
            />
          ))}
        </ul>
      )}
    </>
  );
}

function CreateOrganization() {
  const queryClient = useQueryClient();
  const create = useMutation({
    mutationFn: (body: Schemas["OrganizationCreate"]) =>
      apiFetch<OrganizationRead>("/api/v1/organizations", {
        method: "POST",
        json: body,
        idempotencyKey: crypto.randomUUID(), // a double-click must not create two organizations
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });

  const v = useFormValidation({
    fields: {
      name: { label: "Name", rules: [required("Enter the organization's name."), maxLength(200)] },
      slug: {
        label: "Slug",
        rules: [
          required("Enter a slug, like acme-foods."),
          minLength(3, "Use at least 3 characters."),
          maxLength(63),
          pattern(/^[a-z0-9-]+$/, "Use only lower case letters, digits and dashes."),
        ],
      },
      timezone: { label: "Time zone", rules: [timeZoneRule()] },
    },
    serverError: create.error,
  });

  const onSubmit = v.handleSubmit((form, event) => {
    const formElement = event.currentTarget;
    create.mutate(
      {
        name: String(form.get("name")),
        slug: String(form.get("slug")),
        timezone: String(form.get("timezone")) || "UTC",
      },
      {
        onSuccess: () => {
          formElement.reset();
          v.reset();
        },
      },
    );
  });

  return (
    <form
      {...v.formProps}
      className="border-line mb-6 max-w-3xl space-y-3 rounded border p-4"
      onSubmit={onSubmit}
      aria-label="Create an organization"
    >
      <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
      <div className="grid grid-cols-[1fr_1fr_12rem_auto] items-start gap-3">
        <TextField label="Name" {...v.field("name")} />
        <TextField
          label="Slug"
          hint="Lower case letters, digits and dashes."
          {...v.field("slug")}
        />
        <TextField
          label="Time zone"
          placeholder="UTC"
          hint="Empty means UTC."
          list={`${v.idFor("timezone")}-options`}
          autoComplete="off"
          {...v.field("timezone")}
        />
        <Button type="submit" busy={create.isPending} className="mt-6.5">
          Create
        </Button>
      </div>
      <datalist id={`${v.idFor("timezone")}-options`}>
        {timeZones().map((zone) => (
          <option key={zone} value={zone} />
        ))}
      </datalist>
      <FormError error={v.otherError} />
    </form>
  );
}

function OrganizationRow({
  organization,
  canManage,
}: {
  organization: OrganizationRead;
  canManage: boolean;
}) {
  const { me } = useAuth();
  const [inviting, setInviting] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const invite = useMutation({
    mutationFn: (body: Schemas["InviteMemberRequest"]) =>
      apiFetch(`/api/v1/organizations/${organization.id}/users`, { method: "POST", json: body }),
  });
  const canInvite = canManage && hasPlatformPermission(me, "platform.organization_users.manage");

  const v = useFormValidation({
    fields: {
      email: {
        label: "Admin email",
        rules: [required("Enter the admin's email address."), emailRule()],
      },
      full_name: {
        label: "Admin name",
        rules: [required("Enter the admin's name."), maxLength(200)],
      },
    },
    serverError: invite.error,
  });

  const onSubmit = v.handleSubmit((form) => {
    const email = String(form.get("email"));
    invite.mutate(
      { email, full_name: String(form.get("full_name")), role: "client_admin" },
      {
        onSuccess: () => {
          setSentTo(email);
          setInviting(false);
        },
      },
    );
  });

  return (
    <li className="space-y-2 p-3">
      <div className="flex items-center gap-3">
        <span className="font-medium">{organization.name}</span>
        <span className="text-fg-muted text-sm">
          {organization.slug} · {organization.timezone} · {organization.status}
        </span>
        {canInvite && !inviting ? (
          <Button variant="secondary" className="ml-auto" onClick={() => setInviting(true)}>
            Invite admin
          </Button>
        ) : null}
      </div>
      {sentTo ? <Notice>Admin invitation sent to {sentTo}.</Notice> : null}
      {inviting ? (
        <form
          {...v.formProps}
          className="space-y-3"
          onSubmit={onSubmit}
          aria-label={`Invite an admin to ${organization.name}`}
        >
          <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
          <div className="flex items-start gap-3">
            <TextField label="Admin email" type="email" {...v.field("email")} />
            <TextField label="Admin name" {...v.field("full_name")} />
            <Button type="submit" busy={invite.isPending} className="mt-6.5">
              Send invitation
            </Button>
            <Button variant="secondary" onClick={() => setInviting(false)} className="mt-6.5">
              Cancel
            </Button>
          </div>
          <FormError error={v.otherError} />
        </form>
      ) : null}
    </li>
  );
}
