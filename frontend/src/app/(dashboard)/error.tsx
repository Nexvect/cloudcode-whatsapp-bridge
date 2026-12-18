"use client";

import { RotateCcw, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";

/** Shown in place of a signed-in page that crashed while rendering; the shell stays usable. */
export default function DashboardError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <div
      role="alert"
      className="border-line bg-surface mx-auto mt-12 flex max-w-md flex-col items-center gap-3 rounded-xl border p-8 text-center shadow-xs"
    >
      <span className="bg-danger-subtle text-danger-fg flex size-10 items-center justify-center rounded-full">
        <TriangleAlert aria-hidden="true" className="size-5" />
      </span>
      <h1 className="text-fg text-base font-semibold">Something went wrong on this page</h1>
      <p className="text-fg-muted text-sm">
        The rest of the app still works. Try again, and if it keeps happening, reload the page.
      </p>
      <Button variant="secondary" onClick={retry} className="mt-2">
        <RotateCcw aria-hidden="true" />
        Try again
      </Button>
    </div>
  );
}
