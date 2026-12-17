import type { Metadata } from "next";

import { StatusPanel } from "@/features/system-status/components/status-panel";

export const metadata: Metadata = { title: "System status" };

export default function StatusPage() {
  return (
    <div className="max-w-xl space-y-6">
      <h1 className="text-2xl font-semibold">System status</h1>
      <StatusPanel />
    </div>
  );
}
