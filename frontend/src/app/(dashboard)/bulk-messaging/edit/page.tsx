"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { Loading } from "@/components/ui/page";
import { JobEditor } from "@/features/bulk/job-editor";

/** Static export: the job is chosen with `?id=`; no id means a new job. */
function JobFromQuery() {
  const jobId = useSearchParams().get("id");
  // Remount when the id changes so the form starts from that job's values.
  return <JobEditor key={jobId ?? "new"} jobId={jobId} />;
}

export default function BulkJobEditPage() {
  return (
    <Suspense fallback={<Loading shape="form" rows={4} />}>
      <JobFromQuery />
    </Suspense>
  );
}
