"use client";

import { ArrowRight, ShieldCheck } from "lucide-react";
import Link from "next/link";

import { visibleNavItems } from "@/components/app-shell/navigation";
import { PageHeader } from "@/components/ui/page";
import { useAuth } from "@/lib/auth/auth-provider";

export default function DashboardPage() {
  const { me, membership } = useAuth();
  const isPlatformUser = (me?.platform_roles.length ?? 0) > 0;
  const shortcuts = visibleNavItems(me, membership).filter(
    (item) => item.ready && item.href !== "/" && item.group === "workspace",
  );
  const firstName = me?.user.full_name.split(/\s+/)[0] ?? "";

  return (
    <div className="max-w-4xl space-y-8">
      <PageHeader
        title={`Welcome, ${firstName}`}
        description={
          membership ? (
            <>
              You are working in <strong className="font-medium text-fg">{membership.organization_name}</strong>.
            </>
          ) : isPlatformUser ? (
            "You are a platform administrator."
          ) : (
            "You are not a member of any organization yet. Ask an administrator to invite you."
          )
        }
      />

      {me && !me.user.mfa_enabled ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-warning-line bg-warning-subtle px-4 py-3 text-sm text-warning-fg">
          <ShieldCheck aria-hidden="true" className="size-5 shrink-0" />
          <p className="flex-1">Protect your account with two-step verification.</p>
          <Link href="/settings/security/" className="font-medium underline underline-offset-2">
            Turn it on
          </Link>
        </div>
      ) : null}

      {shortcuts.length > 0 ? (
        <section aria-labelledby="shortcuts-heading">
          <h2 id="shortcuts-heading" className="mb-3 text-sm font-semibold text-fg">
            Jump back in
          </h2>
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {shortcuts.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className="group flex items-center gap-3 rounded-xl border border-line bg-surface p-4 shadow-xs transition-[border-color,box-shadow] hover:border-line-strong hover:shadow-sm"
                  >
                    <span className="flex size-9 items-center justify-center rounded-lg bg-muted text-fg-secondary">
                      <Icon aria-hidden="true" className="size-4" />
                    </span>
                    <span className="flex-1 text-sm font-medium text-fg">{item.label}</span>
                    <ArrowRight
                      aria-hidden="true"
                      className="size-4 text-fg-subtle transition-transform group-hover:translate-x-0.5"
                    />
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      ) : isPlatformUser ? (
        <Link href="/platform/organizations/" className="font-medium text-link underline-offset-2 hover:underline">
          Manage organizations
        </Link>
      ) : null}

      <Link href="/status/" className="inline-block text-sm text-link underline-offset-2 hover:underline">
        Check system status
      </Link>
    </div>
  );
}
