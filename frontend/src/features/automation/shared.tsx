"use client";

import Link from "next/link";
import { useMemo } from "react";

import { useTags } from "@/features/contacts/api";
import type { Names } from "@/features/automation/rule-form";
import { useMembers, useTeams } from "@/features/settings/api";
import { useConnections } from "@/features/whatsapp/api";

/** Team, person and tag names, so a rule can be shown in words instead of ids. */
export function useNames(organizationId: string): Names {
  const teams = useTeams(organizationId);
  const members = useMembers(organizationId);
  const tags = useTags(organizationId);
  return useMemo(
    () => ({
      teams: new Map((teams.data ?? []).map((team) => [team.id, team.name])),
      users: new Map((members.data ?? []).map((member) => [member.user_id, member.full_name])),
      tags: new Map((tags.data ?? []).map((tag) => [tag.id, tag.name])),
    }),
    [teams.data, members.data, tags.data],
  );
}

const LINKS = [
  { href: "/automations/", label: "Rules" },
  { href: "/automations/log/", label: "Run log" },
] as const;

export function AutomationNav({ current }: { current: string }) {
  return (
    <nav aria-label="Automations" className="flex gap-4 border-b border-gray-200 text-sm">
      {LINKS.map((link) => (
        <Link
          key={link.href}
          href={link.href}
          aria-current={link.href === current ? "page" : undefined}
          className={`-mb-px border-b-2 px-1 pb-2 ${
            link.href === current
              ? "border-gray-900 font-medium"
              : "border-transparent text-gray-600"
          }`}
        >
          {link.label}
        </Link>
      ))}
    </nav>
  );
}

export function Badge({
  children,
  tone = "gray",
}: {
  children: string;
  tone?: "gray" | "green" | "amber" | "red";
}) {
  const tones = {
    gray: "bg-gray-100 text-gray-700",
    green: "bg-green-100 text-green-800",
    amber: "bg-amber-100 text-amber-800",
    red: "bg-red-100 text-red-800",
  } as const;
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>{children}</span>
  );
}

export function Checkbox({
  label,
  checked,
  onChange,
  disabled,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      {label}
    </label>
  );
}

/** A list of checkboxes for picking several ids. */
export function MultiPick({
  legend,
  options,
  selected,
  onChange,
  empty = "Nothing to choose from yet.",
}: {
  legend: string;
  options: { id: string; label: string }[];
  selected: readonly string[];
  onChange: (ids: string[]) => void;
  empty?: string;
}) {
  return (
    <fieldset>
      <legend className="text-sm font-medium">{legend}</legend>
      {options.length === 0 ? <p className="text-xs text-gray-500">{empty}</p> : null}
      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
        {options.map((option) => (
          <Checkbox
            key={option.id}
            label={option.label}
            checked={selected.includes(option.id)}
            onChange={(checked) =>
              onChange(
                checked ? [...selected, option.id] : selected.filter((id) => id !== option.id),
              )
            }
          />
        ))}
      </div>
    </fieldset>
  );
}

/** Every WhatsApp number of the organization, as `{ id, label }`. */
export function usePhoneNumbers(organizationId: string) {
  const connections = useConnections(organizationId);
  return useMemo(
    () =>
      (connections.data ?? []).flatMap((connection) =>
        connection.messaging_accounts.flatMap((account) =>
          (account.phone_numbers ?? []).map((number) => ({
            id: number.id,
            label: number.verified_name
              ? `${number.display_phone_number} (${number.verified_name})`
              : number.display_phone_number,
          })),
        ),
      ),
    [connections.data],
  );
}
