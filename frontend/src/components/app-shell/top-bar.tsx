"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { NotificationBell } from "@/features/notifications/notifications";
import { useAuth } from "@/lib/auth/auth-provider";
import { ROLE_LABELS } from "@/lib/auth/permissions";

export function TopBar() {
  const router = useRouter();
  const { me, membership, switchOrganization, signOut } = useAuth();
  const [signingOut, setSigningOut] = useState(false);
  if (!me) return null;

  const memberships = me.memberships;
  return (
    <header className="flex items-center justify-between gap-4 border-b border-gray-200 px-8 py-3">
      <div className="text-sm">
        {/* The switcher appears only when there is a real choice to make. */}
        {memberships.length > 1 ? (
          <label className="flex items-center gap-2">
            <span className="text-gray-600">Organization</span>
            <select
              className="rounded border border-gray-300 bg-white px-2 py-1"
              value={membership?.organization_id}
              onChange={(event) => {
                switchOrganization(event.target.value);
                router.push("/");
              }}
            >
              {memberships.map((m) => (
                <option key={m.organization_id} value={m.organization_id}>
                  {m.organization_name}
                </option>
              ))}
            </select>
          </label>
        ) : membership ? (
          <span className="font-medium">{membership.organization_name}</span>
        ) : null}
      </div>
      <div className="flex items-center gap-4 text-sm">
        <NotificationBell />
        <span className="text-gray-600">
          {me.user.full_name}
          {membership ? ` · ${ROLE_LABELS[membership.role]}` : ""}
        </span>
        <button
          type="button"
          className="text-blue-700 underline disabled:opacity-50"
          disabled={signingOut}
          onClick={() => {
            setSigningOut(true);
            void signOut().finally(() => router.replace("/login/"));
          }}
        >
          Sign out
        </button>
      </div>
    </header>
  );
}
