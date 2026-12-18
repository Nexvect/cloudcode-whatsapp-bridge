"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { Loading } from "@/components/ui/page";
import { RuleEditor } from "@/features/automation/rule-editor";

/** Static export: the rule is chosen with `?id=`; no id means a new rule. */
function RuleFromQuery() {
  const ruleId = useSearchParams().get("id");
  // Remount when the id changes so the form starts from that rule's values.
  return <RuleEditor key={ruleId ?? "new"} ruleId={ruleId} />;
}

export default function AutomationEditPage() {
  return (
    <Suspense fallback={<Loading shape="form" rows={4} />}>
      <RuleFromQuery />
    </Suspense>
  );
}
