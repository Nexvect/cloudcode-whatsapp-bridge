"use client";

import { useReadiness } from "@/features/system-status/api";

const LABELS: Record<string, string> = { database: "Database", redis: "Queue (Redis)" };

export function StatusPanel() {
  const { data, isPending, isError } = useReadiness();

  if (isPending) return <p className="text-sm text-gray-500">Checking system status…</p>;
  if (isError) {
    return (
      <p role="alert" className="text-sm text-red-700">
        Cannot reach the API. Is the backend running?
      </p>
    );
  }

  const healthy = data.status === "ok";
  return (
    <section aria-labelledby="status-heading" className="rounded-lg border border-gray-200 p-6">
      <h2 id="status-heading" className="text-lg font-semibold">
        System status:{" "}
        <span className={healthy ? "text-green-700" : "text-red-700"}>
          {healthy ? "All systems operational" : "Degraded"}
        </span>
      </h2>
      <ul className="mt-4 space-y-2">
        {Object.entries(data.checks).map(([name, state]) => (
          <li key={name} className="flex items-center justify-between text-sm">
            <span>{LABELS[name] ?? name}</span>
            <span className={state === "ok" ? "text-green-700" : "text-red-700"}>
              {state === "ok" ? "OK" : "Unavailable"}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
