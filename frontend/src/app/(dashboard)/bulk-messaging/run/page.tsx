"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { Loading } from "@/components/ui/page";
import { RunMonitor } from "@/features/bulk/runs";

/** Static export: the run is chosen with `?id=`. */
function RunFromQuery() {
  const runId = useSearchParams().get("id") ?? "";
  return <RunMonitor key={runId} runId={runId} />;
}

export default function BulkRunPage() {
  return (
    <Suspense fallback={<Loading shape="detail" />}>
      <RunFromQuery />
    </Suspense>
  );
}
