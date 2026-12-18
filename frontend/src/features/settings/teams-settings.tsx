"use client";

import { useState, type FormEvent } from "react";

import { useConfirm } from "@/components/ui/confirm";
import { Button, FormError, SelectField, TextField } from "@/components/ui/form";
import { Loading, PageHeader } from "@/components/ui/page";
import { QueryError } from "@/components/ui/query-error";
import {
  useMembers,
  useTeamMemberMutations,
  useTeamMembers,
  useTeamMutations,
  useTeams,
  type Team,
} from "@/features/settings/api";
import { RequirePermission } from "@/features/settings/require-permission";
import { useAuth } from "@/lib/auth/auth-provider";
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
  const confirm = useConfirm();
  const [openTeamId, setOpenTeamId] = useState<string | null>(null);
  const canManage = can("teams.manage");

  function onCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const name = String(new FormData(formElement).get("name"));
    mutations.create.mutate({ name, is_default: false }, { onSuccess: () => formElement.reset() });
  }

  return (
    <>
      <PageHeader title="Teams" />
      {canManage ? (
        <form
          className="mb-4 flex max-w-md items-end gap-3"
          onSubmit={onCreate}
          aria-label="Create a team"
        >
          <TextField
            label="New team name"
            name="name"
            required
            maxLength={100}
            className="flex-1"
          />
          <Button type="submit" busy={mutations.create.isPending}>
            Create
          </Button>
        </form>
      ) : null}
      <FormError
        error={mutations.create.error ?? mutations.update.error ?? mutations.archive.error}
      />
      {teams.isPending ? (
        <Loading />
      ) : teams.isError ? (
        <QueryError query={teams} what="teams" />
      ) : teams.data.length === 0 ? (
        <p className="text-fg-muted text-sm">No teams yet.</p>
      ) : (
        <ul className="border-line divide-y rounded border">
          {teams.data.map((team) => (
            <li key={team.id} className="p-3">
              <TeamHeader
                team={team}
                canManage={canManage}
                open={openTeamId === team.id}
                onToggle={() => setOpenTeamId(openTeamId === team.id ? null : team.id)}
                onRename={(name) => mutations.update.mutate({ teamId: team.id, name })}
                onMakeDefault={() => mutations.update.mutate({ teamId: team.id, is_default: true })}
                onArchive={async () => {
                  const ok = await confirm({
                    title: `Archive the team “${team.name}”?`,
                    confirmLabel: "Archive team",
                  });
                  if (ok) mutations.archive.mutate(team.id);
                }}
              />
              {openTeamId === team.id ? (
                <TeamMembersPanel organizationId={organizationId} teamId={team.id} />
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function TeamHeader({
  team,
  canManage,
  open,
  onToggle,
  onRename,
  onMakeDefault,
  onArchive,
}: {
  team: Team;
  canManage: boolean;
  open: boolean;
  onToggle: () => void;
  onRename: (name: string) => void;
  onMakeDefault: () => void;
  onArchive: () => void;
}) {
  return (
    <div className="flex items-center gap-3">
      <button type="button" className="font-medium" aria-expanded={open} onClick={onToggle}>
        {open ? "▾" : "▸"} {team.name}
      </button>
      {team.is_default ? (
        <span className="bg-info-subtle text-info-fg rounded px-2 py-0.5 text-xs">Default</span>
      ) : null}
      {canManage ? (
        <span className="ml-auto flex gap-2">
          <Button
            variant="secondary"
            onClick={() => {
              const name = window.prompt("New team name", team.name)?.trim();
              if (name && name !== team.name) onRename(name);
            }}
          >
            Rename
          </Button>
          {team.is_default ? null : (
            <Button variant="secondary" onClick={onMakeDefault}>
              Make default
            </Button>
          )}
          <Button variant="danger" onClick={onArchive}>
            Archive
          </Button>
        </span>
      ) : null}
    </div>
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
    <div className="mt-3 ml-5 space-y-3">
      {members.isPending ? (
        <Loading />
      ) : members.isError ? (
        <QueryError query={members} what="members" />
      ) : members.data.length === 0 ? (
        <p className="text-fg-muted text-sm">No members in this team.</p>
      ) : (
        <ul className="space-y-1 text-sm">
          {members.data.map((member) => (
            <li key={member.user_id} className="flex items-center gap-3">
              <span>
                {member.full_name} <span className="text-fg-muted">({member.email})</span>
              </span>
              {member.role === "manager" ? (
                <span className="bg-muted rounded px-2 py-0.5 text-xs">Team manager</span>
              ) : null}
              {canEdit ? (
                <button
                  type="button"
                  className="text-danger-fg ml-auto underline"
                  onClick={() => mutations.remove.mutate(member.user_id)}
                >
                  Remove
                </button>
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
