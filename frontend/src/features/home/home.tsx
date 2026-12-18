"use client";

import {
  ArrowRight,
  CircleCheck,
  Circle,
  Inbox,
  MessageSquareShare,
  ShieldCheck,
  Smartphone,
  UserPlus,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";

import { visibleNavItems } from "@/components/app-shell/navigation";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/components/ui/cn";
import { PageHeader } from "@/components/ui/page";
import { Skeleton } from "@/components/ui/skeleton";
import { runQuery, type RunSummary, useRuns } from "@/features/bulk/api";
import { RUN_STATUS_LABELS } from "@/features/bulk/job-form";
import { useConversations, type InboxFilters } from "@/features/inbox/api";
import { useMembers } from "@/features/settings/api";
import { useConnections } from "@/features/whatsapp/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { usePrefetch } from "@/lib/query/prefetch";

/** Bulk runs that are still moving, so the home page can show them. */
export const ACTIVE_RUN_STATUSES: ReadonlySet<RunSummary["status"]> = new Set([
  "preparing",
  "queued",
  "running",
  "pause_requested",
  "paused",
  "cancel_requested",
]);

export type SetupStep = {
  id: "whatsapp" | "team" | "mfa";
  label: string;
  description: string;
  href: string;
  icon: LucideIcon;
  done: boolean;
};

/**
 * The setup checklist: only the steps this person may take, each marked done or not. `null`
 * for a fact means it is still loading, and that step is left out until it is known, so the
 * list does not flash a step as open and then tick it.
 */
export function setupSteps({
  canConnect,
  canInvite,
  hasWorkingNumber,
  memberCount,
  mfaEnabled,
}: {
  canConnect: boolean;
  canInvite: boolean;
  hasWorkingNumber: boolean | null;
  memberCount: number | null;
  mfaEnabled: boolean;
}): SetupStep[] {
  const steps: SetupStep[] = [];
  if (canConnect && hasWorkingNumber !== null) {
    steps.push({
      id: "whatsapp",
      label: "Connect a WhatsApp number",
      description: "Customers' messages start arriving in the inbox.",
      href: "/settings/whatsapp/",
      icon: Smartphone,
      done: hasWorkingNumber,
    });
  }
  if (canInvite && memberCount !== null) {
    steps.push({
      id: "team",
      label: "Invite your team",
      description: "Share the inbox with the people who answer customers.",
      href: "/settings/users/",
      icon: UserPlus,
      done: memberCount > 1,
    });
  }
  steps.push({
    id: "mfa",
    label: "Turn on two-step verification",
    description: "A code from your phone keeps your account safe if your password leaks.",
    href: "/settings/security/",
    icon: ShieldCheck,
    done: mfaEnabled,
  });
  return steps;
}

export function Home() {
  const { me, membership, organizationId, can } = useAuth();
  const isPlatformUser = (me?.platform_roles.length ?? 0) > 0;
  const shortcuts = visibleNavItems(me, membership).filter(
    (item) => item.ready && item.href !== "/" && item.group === "workspace",
  );
  const firstName = me?.user.full_name.split(/\s+/)[0] ?? "";

  return (
    <div className="max-w-5xl space-y-8">
      <PageHeader
        title={firstName ? `Welcome, ${firstName}` : "Welcome"}
        description={
          membership ? (
            <>
              You are working in{" "}
              <strong className="text-fg font-medium">{membership.organization_name}</strong>.
            </>
          ) : isPlatformUser ? (
            "You are a platform administrator."
          ) : (
            "You are not a member of any organization yet. Ask an administrator to invite you."
          )
        }
      />

      {organizationId ? (
        <SetupChecklist
          organizationId={organizationId}
          canConnect={can("meta_accounts.manage")}
          canInvite={can("users.manage")}
          mfaEnabled={me?.user.mfa_enabled ?? true}
        />
      ) : me && !me.user.mfa_enabled ? (
        <SetupList
          steps={setupSteps({
            canConnect: false,
            canInvite: false,
            hasWorkingNumber: null,
            memberCount: null,
            mfaEnabled: false,
          })}
        />
      ) : null}

      {organizationId && can("inbox.handle") ? <Workload organizationId={organizationId} /> : null}
      {organizationId && can("bulk.manage") ? (
        <ActiveSends organizationId={organizationId} />
      ) : null}

      {shortcuts.length > 0 ? (
        <section aria-labelledby="shortcuts-heading">
          <h2 id="shortcuts-heading" className="text-fg mb-3 text-sm font-semibold">
            Jump back in
          </h2>
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {shortcuts.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className="group border-line bg-surface hover:border-line-strong flex items-center gap-3 rounded-xl border p-4 shadow-xs transition-[border-color,box-shadow] hover:shadow-sm"
                  >
                    <span className="bg-muted text-fg-secondary flex size-9 items-center justify-center rounded-lg">
                      <Icon aria-hidden="true" className="size-4" />
                    </span>
                    <span className="text-fg flex-1 text-sm font-medium">{item.label}</span>
                    <ArrowRight
                      aria-hidden="true"
                      className="text-fg-subtle size-4 transition-transform group-hover:translate-x-0.5"
                    />
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      ) : isPlatformUser ? (
        <Link
          href="/platform/organizations/"
          className="text-link font-medium underline-offset-2 hover:underline"
        >
          Manage organizations
        </Link>
      ) : null}

      <Link
        href="/status/"
        className="text-link inline-block text-sm underline-offset-2 hover:underline"
      >
        Check system status
      </Link>
    </div>
  );
}

function SetupChecklist({
  organizationId,
  canConnect,
  canInvite,
  mfaEnabled,
}: {
  organizationId: string;
  canConnect: boolean;
  canInvite: boolean;
  mfaEnabled: boolean;
}) {
  // Hooks run for everyone; the backend refuses people without the permission, and an error
  // only hides that step.
  const connections = useConnections(organizationId);
  const members = useMembers(organizationId);
  const steps = setupSteps({
    canConnect: canConnect && !connections.isError,
    canInvite: canInvite && !members.isError,
    hasWorkingNumber: connections.data
      ? connections.data.some((connection) => connection.state === "active")
      : null,
    memberCount: members.data ? members.data.length : null,
    mfaEnabled,
  });
  return <SetupList steps={steps} />;
}

function SetupList({ steps }: { steps: SetupStep[] }) {
  const done = steps.filter((step) => step.done).length;
  // Gone once everything is done: a finished checklist is noise.
  if (steps.length === 0 || done === steps.length) return null;

  return (
    <section
      aria-labelledby="setup-heading"
      className="border-line bg-surface rounded-xl border shadow-xs"
    >
      <header className="border-line-subtle flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
        <div>
          <h2 id="setup-heading" className="text-fg text-sm font-semibold">
            Finish setting up
          </h2>
          <p className="text-fg-muted mt-0.5 text-sm">
            {done} of {steps.length} done
          </p>
        </div>
        <div
          role="progressbar"
          aria-label="Setup progress"
          aria-valuemin={0}
          aria-valuemax={steps.length}
          aria-valuenow={done}
          className="bg-muted h-1.5 w-32 overflow-hidden rounded-full"
        >
          <div
            className="bg-accent h-full rounded-full transition-[width] duration-300"
            style={{ width: `${(done / steps.length) * 100}%` }}
          />
        </div>
      </header>
      <ul className="divide-line-subtle divide-y">
        {steps.map((step) => {
          const Icon = step.icon;
          return (
            <li key={step.id} className="flex items-center gap-3 px-5 py-3">
              {step.done ? (
                <CircleCheck aria-hidden="true" className="text-success size-5 shrink-0" />
              ) : (
                <Circle aria-hidden="true" className="text-fg-subtle size-5 shrink-0" />
              )}
              <Icon aria-hidden="true" className="text-fg-muted size-4 shrink-0" />
              <div className="min-w-0 flex-1">
                <p
                  className={cn(
                    "text-sm font-medium",
                    step.done ? "text-fg-muted line-through" : "text-fg",
                  )}
                >
                  {step.label}
                  <span className="sr-only">{step.done ? " (done)" : " (to do)"}</span>
                </p>
                {step.done ? null : <p className="text-fg-muted text-sm">{step.description}</p>}
              </div>
              {step.done ? null : (
                <Link
                  href={step.href}
                  className="text-link shrink-0 text-sm font-medium underline-offset-2 hover:underline"
                >
                  Start<span className="sr-only">: {step.label}</span>
                </Link>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Workload({ organizationId }: { organizationId: string }) {
  return (
    <section aria-labelledby="workload-heading">
      <h2 id="workload-heading" className="text-fg mb-3 text-sm font-semibold">
        Your inbox
      </h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <CountTile
          organizationId={organizationId}
          filters={{ assignee: "me", status: "open" }}
          label="Open and assigned to you"
          icon={Inbox}
        />
        <CountTile
          organizationId={organizationId}
          filters={{ assignee: "unassigned", status: "open" }}
          label="Open and unassigned"
          icon={MessageSquareShare}
        />
      </div>
    </section>
  );
}

/** The count of the first page, with "+" when there are more: the API has no count. */
export function pageCount(page: { items: unknown[]; next_cursor?: string | null } | undefined) {
  if (!page) return null;
  return `${page.items.length}${page.next_cursor ? "+" : ""}`;
}

function CountTile({
  organizationId,
  filters,
  label,
  icon: Icon,
}: {
  organizationId: string;
  filters: InboxFilters;
  label: string;
  icon: LucideIcon;
}) {
  const conversations = useConversations(organizationId, filters);
  const count = pageCount(conversations.data?.pages[0]);
  return (
    <Link
      href="/inbox/"
      className="group border-line bg-surface hover:border-line-strong flex items-center gap-4 rounded-xl border p-4 shadow-xs transition-[border-color,box-shadow] hover:shadow-sm"
    >
      <span className="bg-muted text-fg-secondary flex size-10 items-center justify-center rounded-lg">
        <Icon aria-hidden="true" className="size-5" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="text-fg block text-2xl font-semibold tabular-nums">
          {conversations.isError ? (
            <span className="text-fg-muted text-sm font-normal">Not available</span>
          ) : count === null ? (
            <>
              <Skeleton className="my-1 h-6 w-10" />
              <span className="sr-only">Loading</span>
            </>
          ) : (
            count
          )}
        </span>
        <span className="text-fg-muted block text-sm">{label}</span>
      </span>
      <ArrowRight
        aria-hidden="true"
        className="text-fg-subtle size-4 transition-transform group-hover:translate-x-0.5"
      />
    </Link>
  );
}

function ActiveSends({ organizationId }: { organizationId: string }) {
  const runs = useRuns(organizationId, "", null);
  const prefetch = usePrefetch();
  const active = (runs.data?.items ?? []).filter((run) => ACTIVE_RUN_STATUSES.has(run.status));
  if (active.length === 0) return null;
  return (
    <section aria-labelledby="sends-heading">
      <h2 id="sends-heading" className="text-fg mb-3 text-sm font-semibold">
        Bulk sends in progress
      </h2>
      <ul className="border-line bg-surface divide-line-subtle divide-y rounded-xl border shadow-xs">
        {active.map((run) => (
          <li key={run.id}>
            <Link
              href={`/bulk-messaging/run/?id=${encodeURIComponent(run.id)}`}
              {...prefetch(runQuery(organizationId, run.id))}
              className="hover:bg-subtle flex items-center gap-3 px-4 py-3 text-sm transition-colors"
            >
              <span className="text-fg min-w-0 flex-1 truncate font-medium">
                {run.job_name} <span className="text-fg-muted font-normal">#{run.number}</span>
              </span>
              <span className="text-fg-muted tabular-nums">
                {run.eligible_recipients.toLocaleString()} recipients
              </span>
              <Badge tone={run.status === "running" ? "info" : "neutral"} dot>
                {RUN_STATUS_LABELS[run.status]}
              </Badge>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
