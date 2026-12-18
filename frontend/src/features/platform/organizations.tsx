"use client";

/**
 * Platform admins: list organizations, create one, invite its first Client Admin.
 * Health, kill switches and support access are on the Operations page.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { Button, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading, PageHeader, PermissionDenied } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { apiFetch, type OrganizationRead, type Schemas } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-provider";
import { hasPlatformPermission } from "@/lib/auth/permissions";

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

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    create.mutate(
      {
        name: String(form.get("name")),
        slug: String(form.get("slug")),
        timezone: String(form.get("timezone")) || "UTC",
      },
      { onSuccess: () => formElement.reset() },
    );
  }

  return (
    <form
      className="border-line mb-6 grid max-w-3xl grid-cols-[1fr_1fr_10rem_auto] items-end gap-3 rounded border p-4"
      onSubmit={onSubmit}
      aria-label="Create an organization"
    >
      <TextField label="Name" name="name" required maxLength={200} />
      <TextField
        label="Slug"
        name="slug"
        required
        minLength={3}
        maxLength={63}
        pattern="[a-z0-9\-]+"
        hint="Lowercase letters, digits and dashes."
      />
      <TextField label="Time zone" name="timezone" placeholder="UTC" />
      <Button type="submit" busy={create.isPending}>
        Create
      </Button>
      <div className="col-span-4 empty:hidden">
        <FormError error={create.error} />
      </div>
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

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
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
  }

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
          className="flex items-end gap-3"
          onSubmit={onSubmit}
          aria-label={`Invite an admin to ${organization.name}`}
        >
          <TextField label="Admin email" name="email" type="email" required />
          <TextField label="Admin name" name="full_name" required />
          <Button type="submit" busy={invite.isPending}>
            Send invitation
          </Button>
          <Button variant="secondary" onClick={() => setInviting(false)}>
            Cancel
          </Button>
        </form>
      ) : null}
      <FormError error={invite.error} />
    </li>
  );
}
