"use client";

import { RotateCcw, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";

/** Shown in place of a signed-in page that crashed while rendering; the shell stays usable. */
export default function DashboardError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <div
      role="alert"
      className="mx-auto mt-12 flex max-w-md flex-col items-center gap-3 rounded-xl border border-line bg-surface p-8 text-center shadow-xs"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-danger-subtle text-danger-fg">
        <TriangleAlert aria-hidden="true" className="size-5" />
      </span>
      <h1 className="text-base font-semibold text-fg">Something went wrong on this page</h1>
      <p className="text-sm text-fg-muted">
        The rest of the app still works. Try again, and if it keeps happening, reload the page.
      </p>
      <Button variant="secondary" onClick={retry} className="mt-2">
        <RotateCcw aria-hidden="true" />
        Try again
      </Button>
    </div>
  );
}
