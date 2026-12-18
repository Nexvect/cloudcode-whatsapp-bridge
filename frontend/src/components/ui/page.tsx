import { ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";

import { Skeleton } from "@/components/ui/skeleton";

export function PageHeader({
  title,
  description,
  children,
}: {
  title: string;
  description?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-fg text-2xl font-semibold tracking-tight">{title}</h1>
        {description ? <p className="text-fg-muted mt-1 text-sm">{description}</p> : null}
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

/**
 * Loading placeholder: skeleton lines shaped like a page section, plus a status message that
 * screen readers announce (and that tests can find by its text).
 */
export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="space-y-3" aria-busy="true">
      <p role="status" className="sr-only">
        {label}
      </p>
      <Skeleton className="h-4 w-48" />
      <Skeleton className="h-4 w-full max-w-xl" />
      <Skeleton className="h-4 w-full max-w-md" />
    </div>
  );
}

/**
 * Shown when the user may not see a page. The backend would refuse the data anyway (403); this
 * explains WHY instead of showing a broken page.
 */
export function PermissionDenied({ what = "this page" }: { what?: string }) {
  return (
    <div
      role="alert"
      className="border-warning-line bg-warning-subtle text-warning-fg flex max-w-lg gap-3 rounded-xl border p-4"
    >
      <ShieldAlert aria-hidden="true" className="mt-0.5 size-5 shrink-0" />
      <div>
        <p className="font-medium">You do not have access to {what}.</p>
        <p className="mt-1 text-sm">Ask an administrator of your organization if you need it.</p>
      </div>
    </div>
  );
}
