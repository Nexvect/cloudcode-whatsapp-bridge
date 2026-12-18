"use client";

import { Button } from "@/components/ui/button";

/**
 * A bar that sticks to the bottom of the screen while a settings form has unsaved changes,
 * so Save is always in reach on long forms. It sits inside the form: Save submits it.
 */
export function SaveBar({
  dirty,
  busy,
  onDiscard,
  saveLabel = "Save changes",
}: {
  dirty: boolean;
  busy?: boolean;
  onDiscard: () => void;
  saveLabel?: string;
}) {
  if (!dirty && !busy) return null;
  return (
    <div
      role="region"
      aria-label="Unsaved changes"
      className="border-line bg-surface-raised sticky bottom-4 z-10 mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 shadow-lg"
    >
      <p className="text-fg-secondary text-sm">You have unsaved changes.</p>
      <div className="flex gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onDiscard} disabled={busy}>
          Discard
        </Button>
        <Button type="submit" size="sm" busy={busy}>
          {saveLabel}
        </Button>
      </div>
    </div>
  );
}
