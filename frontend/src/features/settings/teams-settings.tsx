"use client";

import {
  Archive,
  ChevronRight,
  MoreHorizontal,
  Pencil,
  Plus,
  Star,
  UsersRound,
} from "lucide-react";
import { useState, type FormEvent } from "react";

import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { useConfirm } from "@/components/ui/confirm";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Menu, MenuItem } from "@/components/ui/menu";
import { toast } from "@/components/ui/toaster";
import { Button, ErrorSummary, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  type Team,
  useMembers,
  useRenameTeam,
  useTeamMemberMutations,
  useTeamMembers,
  useTeamMutations,
  useTeams,
} from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
import { maxLength, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import type { Schemas } from "@/lib/api/client";

export function TeamsSettings() {
  return (
    <RequirePermission permission="teams.read" what="teams">
      {(organizationId) => <Teams organizationId={organizationId} />}
    </RequirePermission>
  );
}

function Teams({ organizationId }: { organizationId: string }) {
  const { can } = useAuth();
  const teams = useTeams(organizationId);
  const mutations = useTeamMutations(organizationId);
  const rename = useRenameTeam(organizationId);
  const confirm = useConfirm();
  const [openTeamId, setOpenTeamId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [renaming, setRenaming] = useState<Team | null>(null);
  const canManage = can("teams.manage");

  function onCreate(name: string) {
    mutations.create.mutate(
      { name, is_default: false },
      {
        onSuccess: () => {
          setCreating(false);
          toast.success(`Team “${name}” created.`);
        },
      },
    );
  }

  function onRename(name: string) {
    if (!renaming) return;
    if (name === renaming.name) {
      setRenaming(null);
      return;
    }
    // The list shows the new name at once; a refusal puts the old one back with a toast.
    rename.mutate({ teamId: renaming.id, name });
    setRenaming(null);
  }

  return (
    <>
      <PageHeader
        title="Teams"
        description="Group people so conversations can be routed to the right team."
      >
        {canManage ? (
          <Button onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" />
            New team
          </Button>
        ) : null}
      </PageHeader>
      <FormError error={mutations.update.error ?? mutations.archive.error} />
      {teams.isPending ? (
        <Loading shape="list" />
      ) : teams.isError ? (
        <QueryError query={teams} what="teams" />
      ) : teams.data.length === 0 ? (
        <EmptyState
          icon={UsersRound}
          title="No teams yet."
          action={
            canManage ? (
              <Button variant="secondary" onClick={() => setCreating(true)}>
                Create a team
              </Button>
            ) : undefined
          }
        >
          Teams let you route conversations and give managers their own people.
        </EmptyState>
      ) : (
        <ul className="space-y-3">
          {teams.data.map((team) => {
            const open = openTeamId === team.id;
            return (
              <li key={team.id}>
                <Card>
                  <div className="flex items-center gap-3 px-4 py-3">
                    <button
                      type="button"
                      className="text-fg hover:text-fg flex min-w-0 flex-1 items-center gap-2 text-left font-medium"
                      aria-expanded={open}
                      aria-controls={`team-${team.id}`}
                      onClick={() => setOpenTeamId(open ? null : team.id)}
                    >
                      <ChevronRight
                        aria-hidden="true"
                        className={cn(
                          "text-fg-muted size-4 shrink-0 transition-transform duration-150",
                          open && "rotate-90",
                        )}
                      />
                      <span className="truncate">{team.name}</span>
                    </button>
                    {team.is_default ? <Badge tone="info">Default</Badge> : null}
                    {canManage ? (
                      <Menu
                        trigger={
                          <button
                            type="button"
                            aria-label={`More for ${team.name}`}
                            className={buttonClasses({ variant: "ghost", size: "icon-sm" })}
                          >
                            <MoreHorizontal aria-hidden="true" />
                          </button>
                        }
                      >
                        <MenuItem onClick={() => setRenaming(team)}>
                          <Pencil aria-hidden="true" />
                          Rename
                        </MenuItem>
                        {team.is_default ? null : (
                          <MenuItem
                            onClick={() =>
                              mutations.update.mutate({ teamId: team.id, is_default: true })
                            }
                          >
                            <Star aria-hidden="true" />
                            Make default
                          </MenuItem>
                        )}
                        <MenuItem
                          tone="danger"
                          onClick={async () => {
                            const ok = await confirm({
                              title: `Archive the team “${team.name}”?`,
                              description:
                                "It stops getting new conversations. Its people keep their accounts.",
                              confirmLabel: "Archive team",
                              tone: "danger",
                            });
                            if (ok) mutations.archive.mutate(team.id);
                          }}
                        >
                          <Archive aria-hidden="true" />
                          Archive
                        </MenuItem>
                      </Menu>
                    ) : null}
                  </div>
                  {open ? (
                    <div id={`team-${team.id}`} className="border-line-subtle border-t px-4 py-3">
                      <TeamMembersPanel organizationId={organizationId} teamId={team.id} />
                    </div>
                  ) : null}
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      {canManage ? (
        <>
          <Dialog open={creating} onOpenChange={setCreating} title="Create a team">
            <TeamNameForm
              formLabel="Create a team"
              fieldLabel="Team name"
              submitLabel="Create team"
              busy={mutations.create.isPending}
              error={mutations.create.error}
              onSave={onCreate}
            />
          </Dialog>
          <Dialog
            open={renaming !== null}
            onOpenChange={(open) => (open ? null : setRenaming(null))}
            title={renaming ? `Rename “${renaming.name}”` : "Rename team"}
          >
            <TeamNameForm
              key={renaming?.id}
              formLabel="Rename team"
              fieldLabel="New team name"
              submitLabel="Save name"
              initial={renaming?.name}
              busy={false}
              error={null}
              onSave={onRename}
            />
          </Dialog>
        </>
      ) : null}
    </>
  );
}

function TeamNameForm({
  formLabel,
  fieldLabel,
  submitLabel,
  initial,
  busy,
  error,
  onSave,
}: {
  formLabel: string;
  fieldLabel: string;
  submitLabel: string;
  initial?: string;
  busy: boolean;
  error: unknown;
  onSave: (name: string) => void;
}) {
  const v = useFormValidation({
    fields: {
      name: { label: fieldLabel, rules: [required("Enter a name for the team."), maxLength(100)] },
    },
    serverError: error,
  });
  const onSubmit = v.handleSubmit((form) => onSave(String(form.get("name")).trim()));
  return (
    <form {...v.formProps} className="space-y-4" onSubmit={onSubmit} aria-label={formLabel}>
      <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
      <TextField label={fieldLabel} defaultValue={initial} {...v.field("name")} />
      <FormError error={v.otherError} />
      <div className="flex justify-end">
        <Button type="submit" busy={busy}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}

function TeamMembersPanel({ organizationId, teamId }: { organizationId: string; teamId: string }) {
  const { can } = useAuth();
  const members = useTeamMembers(organizationId, teamId);
  const mutations = useTeamMemberMutations(organizationId, teamId);
  // Admins have teams.manage; managers have teams.members.manage (and the backend also checks
  // that a manager manages THIS team). Show the controls to both; the API has the last word.
  const canEdit = can("teams.manage") || can("teams.members.manage");

  return (
    <div className="space-y-3">
      {members.isPending ? (
        <Loading shape="list" rows={3} />
      ) : members.isError ? (
        <QueryError query={members} what="members" />
      ) : members.data.length === 0 ? (
        <p className="text-fg-muted text-sm">No one is in this team yet.</p>
      ) : (
        <ul className="divide-line-subtle divide-y text-sm">
          {members.data.map((member) => (
            <li key={member.user_id} className="flex items-center gap-3 py-2">
              <Avatar name={member.full_name} size="sm" />
              <span className="min-w-0 flex-1">
                <span className="text-fg block truncate">{member.full_name}</span>
                <span className="text-fg-muted block truncate text-xs">{member.email}</span>
              </span>
              {member.role === "manager" ? <Badge>Team manager</Badge> : null}
              {canEdit ? (
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`Remove ${member.full_name} from this team`}
                  onClick={() => mutations.remove.mutate(member.user_id)}
                >
                  Remove
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <FormError error={mutations.add.error ?? mutations.remove.error} />
      {canEdit && can("users.read") ? (
        <AddTeamMember
          organizationId={organizationId}
          existing={new Set(members.data?.map((m) => m.user_id))}
          busy={mutations.add.isPending}
          onAdd={(body) => mutations.add.mutate(body)}
        />
      ) : null}
    </div>
  );
}

function AddTeamMember({
  organizationId,
  existing,
  busy,
  onAdd,
}: {
  organizationId: string;
  existing: Set<string>;
  busy: boolean;
  onAdd: (body: Schemas["TeamMemberAdd"]) => void;
}) {
  const people = useMembers(organizationId);
  const candidates = (people.data ?? []).filter(
    (person) => person.status === "active" && !existing.has(person.user_id),
  );
  if (candidates.length === 0) return null;

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    onAdd({
      user_id: String(form.get("user_id")),
      role: form.get("role") as Schemas["TeamRole"],
    });
  }

  return (
    <form
      className="flex max-w-lg items-end gap-3"
      onSubmit={onSubmit}
      aria-label="Add a team member"
    >
      <SelectField label="Add person" name="user_id" className="flex-1">
        {candidates.map((person) => (
          <option key={person.user_id} value={person.user_id}>
            {person.full_name}
          </option>
        ))}
      </SelectField>
      <SelectField label="As" name="role" defaultValue="member">
        <option value="member">Member</option>
        <option value="manager">Team manager</option>
      </SelectField>
      <Button type="submit" busy={busy}>
        Add
      </Button>
    </form>
  );
}
