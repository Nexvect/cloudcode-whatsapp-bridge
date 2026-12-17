"use client";

import Link from "next/link";

import { useAuth } from "@/lib/auth/auth-provider";

export default function DashboardPage() {
  const { me, membership } = useAuth();
  const isPlatformUser = (me?.platform_roles.length ?? 0) > 0;

  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-semibold">Welcome, {me?.user.full_name}</h1>
      {membership ? (
        <p className="text-gray-600">
          You are working in <strong>{membership.organization_name}</strong>. Inbox, Bulk Messaging,
          Contacts and Automations arrive in the next phases.
        </p>
      ) : isPlatformUser ? (
        <p className="text-gray-600">
          You are a platform administrator.{" "}
          <Link href="/platform/organizations/" className="text-blue-700 underline">
            Manage organizations
          </Link>
          .
        </p>
      ) : (
        <p className="text-gray-600">
          You are not a member of any organization yet. Ask an administrator to invite you.
        </p>
      )}
      {me && !me.user.mfa_enabled ? (
        <p className="rounded bg-amber-50 px-3 py-2 text-sm">
          Protect your account:{" "}
          <Link href="/settings/security/" className="text-blue-700 underline">
            turn on two-step verification
          </Link>
          .
        </p>
      ) : null}
      <Link href="/status/" className="block text-blue-700 underline">
        Check system status
      </Link>
    </div>
  );
}
