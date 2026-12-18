"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { Loading } from "@/components/ui/page";
import { InboxPage } from "@/features/inbox/inbox";

/** Static export: the open conversation is chosen with `?id=` rather than a route segment. */
function InboxFromQuery() {
  return <InboxPage conversationId={useSearchParams().get("id")} />;
}

export default function Page() {
  return (
    <Suspense fallback={<Loading shape="list" rows={6} />}>
      <InboxFromQuery />
    </Suspense>
  );
}
