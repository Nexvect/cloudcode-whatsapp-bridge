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
      <div className="bg-canvas flex min-h-screen">
        <div
          aria-hidden="true"
          className="border-line bg-sidebar hidden w-60 shrink-0 border-r lg:block"
        />
        <div className="flex-1">
          <div aria-hidden="true" className="border-line h-14 border-b" />
          <div className="p-8">
            <Loading label={status === "loading" ? "Loading…" : "Redirecting to sign in…"} />
          </div>
        </div>
      </div>
    );
  }
  return children;
}
