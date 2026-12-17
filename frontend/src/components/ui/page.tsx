import type { ReactNode } from "react";

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-6 flex items-center justify-between gap-4">
      <h1 className="text-2xl font-semibold">{title}</h1>
      {children}
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <p role="status" className="text-sm text-gray-500">
      {label}
    </p>
  );
}

/**
 * Shown when the user may not see a page. The backend would refuse the data anyway (403); this
 * explains WHY instead of showing a broken page.
 */
export function PermissionDenied({ what = "this page" }: { what?: string }) {
  return (
    <div role="alert" className="max-w-lg rounded border border-amber-300 bg-amber-50 p-4">
      <p className="font-medium">You do not have access to {what}.</p>
      <p className="mt-1 text-sm text-gray-700">
        Ask an administrator of your organization if you need it.
      </p>
    </div>
  );
}
