import { ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/components/ui/cn";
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

export type LoadingShape = "lines" | "table" | "list" | "cards" | "form" | "detail";

/** Hidden for 300 ms, then fades in: a fast answer never flashes a placeholder. */
const delayedReveal = "opacity-0 [animation:reveal_150ms_var(--ease-enter)_300ms_forwards]";

function Lines() {
  return (
    <span className="block space-y-3">
      <Skeleton className="h-4 w-48" />
      <Skeleton className="h-4 w-full max-w-xl" />
      <Skeleton className="h-4 w-full max-w-md" />
    </span>
  );
}

function TableShape({ rows, columns }: { rows: number; columns: number }) {
  return (
    <span className="border-line bg-surface block overflow-hidden rounded-xl border">
      <span className="border-line bg-subtle flex gap-6 border-b px-3 py-2.5">
        {Array.from({ length: columns }, (_, column) => (
          <Skeleton
            key={column}
            className={cn("h-3", column === 0 ? "w-24" : "w-16", column > 1 && "hidden sm:block")}
          />
        ))}
      </span>
      {Array.from({ length: rows }, (_, row) => (
        <span
          key={row}
          className="border-line-subtle flex items-center gap-6 border-b px-3 py-3 last:border-0"
        >
          {Array.from({ length: columns }, (_, column) => (
            <Skeleton
              key={column}
              className={cn(
                column === 0 ? "h-4 w-36" : "h-3 w-20",
                column > 1 && "hidden sm:block",
              )}
            />
          ))}
        </span>
      ))}
    </span>
  );
}

function ListShape({ rows }: { rows: number }) {
  return (
    <span className="border-line bg-surface divide-line-subtle block divide-y overflow-hidden rounded-xl border">
      {Array.from({ length: rows }, (_, row) => (
        <span key={row} className="flex items-center gap-3 px-4 py-3">
          <span className="block flex-1 space-y-1.5">
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="h-3 w-1/2" />
          </span>
          <Skeleton className="h-5 w-16 rounded-full" />
        </span>
      ))}
    </span>
  );
}

function CardsShape({ rows }: { rows: number }) {
  return (
    <span className="block space-y-4">
      <span className="grid gap-4 sm:grid-cols-3">
        {Array.from({ length: 3 }, (_, card) => (
          <span key={card} className="border-line bg-surface block space-y-2 rounded-xl border p-4">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-7 w-16" />
          </span>
        ))}
      </span>
      <ListShape rows={rows} />
    </span>
  );
}

function FormShape({ rows }: { rows: number }) {
  return (
    <span className="border-line bg-surface block max-w-2xl space-y-5 rounded-xl border p-5">
      <Skeleton className="h-5 w-40" />
      {Array.from({ length: rows }, (_, field) => (
        <span key={field} className="block space-y-2">
          <Skeleton className="h-3 w-28" />
          <Skeleton className="h-9 w-full" />
        </span>
      ))}
      <Skeleton className="h-9 w-24" />
    </span>
  );
}

function DetailShape({ rows }: { rows: number }) {
  return (
    <span className="block space-y-6">
      <span className="block space-y-2">
        <Skeleton className="h-7 w-56" />
        <Skeleton className="h-4 w-72" />
      </span>
      {Array.from({ length: 2 }, (_, section) => (
        <span
          key={section}
          className="border-line bg-surface block space-y-3 rounded-xl border p-5"
        >
          <Skeleton className="h-4 w-32" />
          {Array.from({ length: rows }, (_, line) => (
            <Skeleton key={line} className={cn("h-3", line % 2 ? "w-2/3" : "w-full max-w-lg")} />
          ))}
        </span>
      ))}
    </span>
  );
}

/**
 * Loading placeholder shaped like what is coming (a table, a list, cards, a form or a detail
 * page), so nothing jumps when the data lands. The skeleton fades in only after 300 ms, so a fast
 * answer shows no placeholder at all. The status message is there at once for screen readers
 * (and tests).
 */
export function Loading({
  label = "Loading…",
  shape = "lines",
  rows,
  columns = 4,
}: {
  label?: string;
  shape?: LoadingShape;
  /** Rows of a table or list, fields of a form, lines per section of a detail page. */
  rows?: number;
  columns?: number;
}) {
  return (
    <div aria-busy="true">
      <p role="status" className="sr-only">
        {label}
      </p>
      <span aria-hidden="true" data-shape={shape} className={cn("block", delayedReveal)}>
        {shape === "table" ? <TableShape rows={rows ?? 6} columns={columns} /> : null}
        {shape === "list" ? <ListShape rows={rows ?? 4} /> : null}
        {shape === "cards" ? <CardsShape rows={rows ?? 3} /> : null}
        {shape === "form" ? <FormShape rows={rows ?? 3} /> : null}
        {shape === "detail" ? <DetailShape rows={rows ?? 3} /> : null}
        {shape === "lines" ? <Lines /> : null}
      </span>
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
