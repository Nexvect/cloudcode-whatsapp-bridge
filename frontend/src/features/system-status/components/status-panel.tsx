"use client";

import { RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Skeleton } from "@/components/ui/skeleton";
import { useReadiness } from "@/features/system-status/api";

const LABELS: Record<string, string> = { database: "Database", redis: "Queue (Redis)" };

function Dot({ ok }: { ok: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "size-2.5 shrink-0 rounded-full ring-4",
        ok ? "bg-success ring-success/15" : "bg-danger ring-danger/15",
      )}
    />
  );
}

export function StatusPanel() {
  const readiness = useReadiness();
  const { data, isPending, isError, dataUpdatedAt, isFetching, refetch } = readiness;

  if (isPending) {
    return (
      <section className="border-line bg-surface rounded-xl border p-6 shadow-xs">
        <p role="status" className="sr-only">
          Checking system status…
        </p>
        <Skeleton className="h-5 w-56" />
        <Skeleton className="mt-5 h-4 w-full" />
        <Skeleton className="mt-3 h-4 w-full" />
      </section>
    );
  }

  const healthy = !isError && data?.status === "ok";
  const checks = Object.entries(data?.checks ?? {});
  return (
    <section
      aria-labelledby="status-heading"
      className="border-line bg-surface rounded-xl border shadow-xs"
    >
      <header className="border-line-subtle flex flex-wrap items-center gap-3 border-b px-6 py-4">
        <Dot ok={healthy} />
        <h2 id="status-heading" className="text-fg flex-1 text-base font-semibold">
          {isError
            ? "Can't reach the server"
            : healthy
              ? "All systems operational"
              : "Some systems are down"}
        </h2>
        <Button variant="ghost" size="sm" busy={isFetching} onClick={() => void refetch()}>
          <RotateCw aria-hidden="true" />
          Check again
        </Button>
      </header>
      {isError ? (
        <p role="alert" className="text-fg-muted px-6 py-4 text-sm">
          We couldn&apos;t reach the server. Check your connection, then select Check again.
        </p>
      ) : checks.length > 0 ? (
        <ul className="divide-line-subtle divide-y">
          {checks.map(([name, state]) => (
            <li key={name} className="flex items-center gap-3 px-6 py-3 text-sm">
              <Dot ok={state === "ok"} />
              <span className="text-fg flex-1">{LABELS[name] ?? name}</span>
              <span className={state === "ok" ? "text-success-fg" : "text-danger-fg"}>
                {state === "ok" ? "Working" : "Unavailable"}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      <p className="text-fg-muted border-line-subtle border-t px-6 py-3 text-xs">
        {dataUpdatedAt
          ? `Last checked at ${new Date(dataUpdatedAt).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
            })}. Checks again every 15 seconds.`
          : "Checks every 15 seconds."}
      </p>
    </section>
  );
}
