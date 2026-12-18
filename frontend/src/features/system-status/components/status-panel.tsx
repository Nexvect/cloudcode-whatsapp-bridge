"use client";

import { useReadiness } from "@/features/system-status/api";

const LABELS: Record<string, string> = { database: "Database", redis: "Queue (Redis)" };

export function StatusPanel() {
  const { data, isPending, isError } = useReadiness();

  if (isPending) return <p className="text-fg-muted text-sm">Checking system status…</p>;
  if (isError) {
    return (
      <p role="alert" className="text-danger-fg text-sm">
        Cannot reach the API. Is the backend running?
      </p>
    );
  }

  const healthy = data.status === "ok";
  return (
    <section aria-labelledby="status-heading" className="border-line rounded-lg border p-6">
      <h2 id="status-heading" className="text-lg font-semibold">
        System status:{" "}
        <span className={healthy ? "text-success-fg" : "text-danger-fg"}>
          {healthy ? "All systems operational" : "Degraded"}
        </span>
      </h2>
      <ul className="mt-4 space-y-2">
        {Object.entries(data.checks).map(([name, state]) => (
          <li key={name} className="flex items-center justify-between text-sm">
            <span>{LABELS[name] ?? name}</span>
            <span className={state === "ok" ? "text-success-fg" : "text-danger-fg"}>
              {state === "ok" ? "OK" : "Unavailable"}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
