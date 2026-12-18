"use client";

import { useState, type FormEvent } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, Notice, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { useMemberMutations, useMembers, type Member } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { ROLE_LABELS } from "@/lib/auth/permissions";
import type { Schemas } from "@/lib/api/client";

type Role = Schemas["OrganizationRole"];
const ROLES = Object.keys(ROLE_LABELS) as Role[];

export function UsersSettings() {
  return (
    <RequirePermission permission="users.read" what="the user list">
      {(organizationId) => <Users organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Users({ organizationId }: { organizationId: string }) {
  const { can, me } = useAuth();
  const members = useMembers(organizationId);
  const mutations = useMemberMutations(organizationId);
  const confirm = useConfirm();
  const canManage = can("users.manage");

  // One error line for the row actions (e.g. LAST_ADMIN: "an organization needs an admin").
  const rowError = mutations.update.error ?? mutations.deactivate.error;

  return (
    <>
      <PageHeader title="Users" />
      {canManage ? <InviteForm organizationId={organizationId} /> : null}
      <FormError error={rowError} />
      {members.isPending ? (
        <Loading />
      ) : members.isError ? (
        <QueryError query={members} what="members" />
      ) : (
        <table className="mt-4 w-full text-left text-sm">
          <thead className="text-fg-muted border-b">
            <tr>
              <th className="py-2">Name</th>
              <th>Email</th>
              <th>Role</th>
              <th>Status</th>
              <th>2-step</th>
              {canManage ? <th className="sr-only">Actions</th> : null}
            </tr>
          </thead>
          <tbody>
            {members.data.map((member) => (
              <MemberRow
                key={member.membership_id}
                member={member}
                isSelf={member.user_id === me?.user.id}
                canManage={canManage}
                onRole={(role) => mutations.update.mutate({ userId: member.user_id, role })}
                onReactivate={() =>
                  mutations.update.mutate({ userId: member.user_id, status: "active" })
                }
                onDeactivate={async () => {
                  const ok = await confirm({
                    title: `Remove ${member.full_name} from this organization?`,
                    description: "They lose access straight away. You can invite them again later.",
                    confirmLabel: "Remove user",
                    tone: "danger",
                  });
                  if (ok) mutations.deactivate.mutate(member.user_id);
                }}
              />
            ))}
          </tbody>
        </table>
      )}
      {members.hasNextPage ? (
        <Button
          variant="secondary"
          className="mt-4"
          busy={members.isFetchingNextPage}
          onClick={() => void members.fetchNextPage()}
        >
          Load more
        </Button>
      ) : null}
    </>
  );
}

function MemberRow({
  member,
  isSelf,
  canManage,
  onRole,
  onReactivate,
  onDeactivate,
}: {
  member: Member;
  isSelf: boolean;
  canManage: boolean;
  onRole: (role: Role) => void;
  onReactivate: () => void;
  onDeactivate: () => void;
}) {
  // You cannot change your own role or remove yourself here: an easy way to lock yourself out.
  const editable = canManage && !isSelf && member.status !== "deactivated";
  return (
    <tr className="border-b">
      <td className="py-2">
        {member.full_name}
        {isSelf ? <span className="text-fg-muted ml-1">(you)</span> : null}
      </td>
      <td>{member.email}</td>
      <td>
        {editable ? (
          <select
            aria-label={`Role of ${member.full_name}`}
            className="border-line-strong bg-surface rounded border px-1 py-0.5"
            value={member.role}
            onChange={(event) => onRole(event.target.value as Role)}
          >
            {ROLES.map((role) => (
              <option key={role} value={role}>
                {ROLE_LABELS[role]}
              </option>
            ))}
          </select>
        ) : (
          ROLE_LABELS[member.role]
        )}
      </td>
      <td className="capitalize">{member.status}</td>
      <td>{member.mfa_enabled ? "On" : "Off"}</td>
      {canManage ? (
        <td className="text-right">
          {isSelf ? null : member.status === "deactivated" ? (
            <Button variant="secondary" onClick={onReactivate}>
              Reactivate
            </Button>
          ) : (
            <Button variant="danger" onClick={onDeactivate}>
              Remove
            </Button>
          )}
        </td>
      ) : null}
    </tr>
  );
}

function InviteForm({ organizationId }: { organizationId: string }) {
  const { invite } = useMemberMutations(organizationId);
  const [invitedEmail, setInvitedEmail] = useState<string | null>(null);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const email = String(form.get("email"));
    setInvitedEmail(null);
    invite.mutate(
      { email, full_name: String(form.get("full_name")), role: form.get("role") as Role },
      {
        onSuccess: () => {
          setInvitedEmail(email);
          formElement.reset();
        },
      },
    );
  }

  return (
    <form
      className="border-line mb-4 grid max-w-3xl grid-cols-[1fr_1fr_10rem_auto] items-end gap-3 rounded border p-4"
      onSubmit={onSubmit}
      aria-label="Invite a user"
    >
      <TextField label="Email" name="email" type="email" required />
      <TextField label="Name" name="full_name" required maxLength={200} />
      <SelectField label="Role" name="role" defaultValue="agent">
        {ROLES.map((role) => (
          <option key={role} value={role}>
            {ROLE_LABELS[role]}
          </option>
        ))}
      </SelectField>
      <Button type="submit" busy={invite.isPending}>
        Invite
      </Button>
      <div className="col-span-4 space-y-2 empty:hidden">
        <FormError error={invite.error} />
        {invitedEmail ? <Notice>Invitation sent to {invitedEmail}.</Notice> : null}
      </div>
    </form>
  );
}
