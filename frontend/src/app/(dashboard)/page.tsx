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

      {me && !me.user.mfa_enabled ? (
        <div className="border-warning-line bg-warning-subtle text-warning-fg flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3 text-sm">
          <ShieldCheck aria-hidden="true" className="size-5 shrink-0" />
          <p className="flex-1">Protect your account with two-step verification.</p>
          <Link href="/settings/security/" className="font-medium underline underline-offset-2">
            Turn it on
          </Link>
        </div>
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
