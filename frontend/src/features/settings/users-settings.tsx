"use client";

import { MoreHorizontal, RotateCcw, UserMinus, UserPlus } from "lucide-react";
import { useState } from "react";

import { Avatar } from "@/components/ui/avatar";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { buttonClasses } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm";
import { Dialog } from "@/components/ui/dialog";
import {
  Button,
  ErrorSummary,
  FormError,
  Notice,
  SelectField,
  TextField,
} from "@/components/ui/form";
import { Menu, MenuItem } from "@/components/ui/menu";
import { PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import { SkeletonTableRows, Table, TD, TH, THead, TR } from "@/components/ui/table";
import { useMemberMutations, useMembers, type Member } from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { ROLE_LABELS } from "@/lib/auth/permissions";
import { email as emailRule, maxLength, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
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
  const [inviting, setInviting] = useState(false);

  // One error line for the row actions (e.g. LAST_ADMIN: "an organization needs an admin").
  const rowError = mutations.update.error ?? mutations.deactivate.error;

  return (
    <>
      <PageHeader
        title="Users"
        description="Everyone who can sign in to this organization, and what they can do."
      >
        {canManage ? (
          <Button onClick={() => setInviting(true)}>
            <UserPlus aria-hidden="true" />
            Invite user
          </Button>
        ) : null}
      </PageHeader>
      <FormError error={rowError} />
      {members.isError ? (
        <QueryError query={members} what="members" />
      ) : (
        <Table aria-busy={members.isPending || undefined}>
          <caption className="sr-only">Users</caption>
          <THead>
            <tr>
              <TH scope="col">Name</TH>
              <TH scope="col">Role</TH>
              <TH scope="col" className="hidden sm:table-cell">
                Status
              </TH>
              <TH scope="col" className="hidden md:table-cell">
                2-step
              </TH>
              {canManage ? (
                <TH scope="col">
                  <span className="sr-only">Actions</span>
                </TH>
              ) : null}
            </tr>
          </THead>
          <tbody>
            {members.isPending ? (
              <SkeletonTableRows columns={canManage ? 5 : 4} />
            ) : (
              members.data.map((member) => (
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
                      description:
                        "They lose access straight away. You can invite them again later.",
                      confirmLabel: "Remove user",
                      tone: "danger",
                    });
                    if (ok) mutations.deactivate.mutate(member.user_id);
                  }}
                />
              ))
            )}
          </tbody>
        </Table>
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
      {canManage ? (
        <Dialog
          open={inviting}
          onOpenChange={setInviting}
          title="Invite a user"
          description="They get an email with a link to set a password and join."
        >
          <InviteForm organizationId={organizationId} />
        </Dialog>
      ) : null}
    </>
  );
}

const STATUS_TONE: Record<string, BadgeTone> = {
  active: "success",
  invited: "info",
  deactivated: "neutral",
};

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
    <TR>
      <TD>
        <div className="flex items-center gap-3">
          <Avatar name={member.full_name} size="sm" />
          <div className="min-w-0">
            <p className="text-fg truncate font-medium">
              {member.full_name}
              {isSelf ? <span className="text-fg-muted ml-1 font-normal">(you)</span> : null}
            </p>
            <p className="text-fg-muted truncate text-xs">{member.email}</p>
          </div>
        </div>
      </TD>
      <TD>
        {editable ? (
          <select
            aria-label={`Role of ${member.full_name}`}
            className="border-line-strong bg-surface text-ui h-8 rounded-md border px-2"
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
      </TD>
      <TD className="hidden sm:table-cell">
        <Badge tone={STATUS_TONE[member.status] ?? "neutral"} dot>
          <span className="capitalize">{member.status}</span>
        </Badge>
      </TD>
      <TD className="hidden md:table-cell">
        {member.mfa_enabled ? (
          <Badge tone="success">On</Badge>
        ) : (
          <span className="text-fg-muted">Off</span>
        )}
      </TD>
      {canManage ? (
        <TD className="w-12 text-right">
          {isSelf ? null : (
            <Menu
              trigger={
                <button
                  type="button"
                  aria-label={`More for ${member.full_name}`}
                  className={buttonClasses({ variant: "ghost", size: "icon-sm" })}
                >
                  <MoreHorizontal aria-hidden="true" />
                </button>
              }
            >
              {member.status === "deactivated" ? (
                <MenuItem onClick={onReactivate}>
                  <RotateCcw aria-hidden="true" />
                  Reactivate
                </MenuItem>
              ) : (
                <MenuItem tone="danger" onClick={onDeactivate}>
                  <UserMinus aria-hidden="true" />
                  Remove from organization
                </MenuItem>
              )}
            </Menu>
          )}
        </TD>
      ) : null}
    </TR>
  );
}

function InviteForm({ organizationId }: { organizationId: string }) {
  const { invite } = useMemberMutations(organizationId);
  const [invitedEmail, setInvitedEmail] = useState<string | null>(null);
  const v = useFormValidation({
    fields: {
      email: {
        label: "Email",
        rules: [required("Enter the email address to send the invitation to."), emailRule()],
      },
      full_name: {
        label: "Name",
        rules: [required("Enter the person's name."), maxLength(200)],
      },
    },
    serverError: invite.error,
  });

  const onSubmit = v.handleSubmit((form, event) => {
    const formElement = event.currentTarget;
    const email = String(form.get("email"));
    setInvitedEmail(null);
    invite.mutate(
      { email, full_name: String(form.get("full_name")), role: form.get("role") as Role },
      {
        onSuccess: () => {
          setInvitedEmail(email);
          // Cleared only after it worked, so a failed invite keeps what was typed.
          formElement.reset();
          v.reset();
        },
      },
    );
  });

  return (
    <form {...v.formProps} className="space-y-4" onSubmit={onSubmit} aria-label="Invite a user">
      <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
      <TextField label="Email" type="email" autoComplete="off" {...v.field("email")} />
      <TextField label="Name" autoComplete="off" {...v.field("full_name")} />
      <SelectField
        label="Role"
        name="role"
        defaultValue="agent"
        hint="You can change it later from the user list."
      >
        {ROLES.map((role) => (
          <option key={role} value={role}>
            {ROLE_LABELS[role]}
          </option>
        ))}
      </SelectField>
      <FormError error={v.otherError} />
      {invitedEmail ? <Notice>Invitation sent to {invitedEmail}.</Notice> : null}
      <div className="flex justify-end">
        <Button type="submit" busy={invite.isPending}>
          Send invitation
        </Button>
      </div>
    </form>
  );
}
