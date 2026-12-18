"use client";

import { RotateCw, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { errorMessage } from "@/lib/api/error-message";

/**
 * A list or page that could not load: what went wrong, and a Retry button that refetches.
 * Use it for query errors; form and action errors keep `FormError`, because there is nothing
 * to retry until the person changes something.
 */
export function QueryError({
  query,
  what,
  className,
}: {
  query: { error: unknown; refetch: () => unknown; isFetching?: boolean };
  /** "contacts", "this report": completes "Could not load …". */
  what?: string;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={cn(
        "border-danger-line bg-danger-subtle text-danger-fg flex flex-wrap items-start gap-3 rounded-xl border px-4 py-3 text-sm",
        className,
      )}
    >
      <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{what ? `Could not load ${what}.` : "Could not load this."}</p>
        <p className="mt-0.5 opacity-90">{errorMessage(query.error)}</p>
      </div>
      <Button
        variant="secondary"
        size="sm"
        busy={Boolean(query.isFetching)}
        onClick={() => void query.refetch()}
      >
        <RotateCw aria-hidden="true" />
        Retry
      </Button>
    </div>
  );
}
