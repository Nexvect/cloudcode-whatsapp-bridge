"use client";

import Link from "next/link";

import { SETTINGS_SECTIONS } from "@/components/app-shell/navigation";
import { PageHeader } from "@/components/ui/page";
import { useAuth } from "@/lib/auth/auth-provider";

const DESCRIPTIONS: Record<string, string> = {
  "/settings/organization/": "Name and time zone.",
  "/settings/users/": "Invite people, change roles, remove access.",
  "/settings/teams/": "Group people and route conversations.",
  "/settings/whatsapp/": "Connected numbers and their health.",
  "/settings/audit/": "Who changed what, and when.",
  "/settings/support-access/": "When the support team looked at your data.",
  "/settings/security/": "Your password and 2-step verification.",
};

/** The settings start page: one card per section the person can open. */
export function SettingsOverview() {
  const { can } = useAuth();
  const sections = SETTINGS_SECTIONS.filter((s) => !s.permission || can(s.permission));
  return (
    <>
      <PageHeader title="Settings" />
      <ul className="grid gap-3 sm:grid-cols-2">
        {sections.map((section) => (
          <li key={section.href}>
            <Link
              href={section.href}
              className="border-line bg-surface hover:border-line-strong hover:bg-subtle block rounded-xl border p-4 shadow-xs transition-colors"
            >
              <span className="text-fg block text-sm font-semibold">{section.label}</span>
              <span className="text-fg-muted mt-1 block text-sm">
                {DESCRIPTIONS[section.href] ?? ""}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
