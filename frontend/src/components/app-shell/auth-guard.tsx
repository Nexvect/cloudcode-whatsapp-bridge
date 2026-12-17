"use client";

/**
 * Route guard for the signed-in area. It only decides what to SHOW; the API enforces access.
 *
 *   loading     ──► "Loading…" (the silent refresh is running)
 *   signed_out  ──► redirect to /login/?next=<this page>
 *   signed_in   ──► the page
 */
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { Loading } from "@/components/ui/page";
import { useAuth } from "@/lib/auth/auth-provider";

export function AuthGuard({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "signed_out") {
      router.replace(`/login/?next=${encodeURIComponent(pathname)}`);
    }
  }, [status, router, pathname]);

  if (status !== "signed_in") {
    return (
      <div className="p-8">
        <Loading label={status === "loading" ? "Loading…" : "Redirecting to sign in…"} />
      </div>
    );
  }
  return children;
}
