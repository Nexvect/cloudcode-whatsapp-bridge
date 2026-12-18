import type { HTMLAttributes } from "react";

import { cn } from "@/components/ui/cn";

export type BadgeTone = "neutral" | "success" | "warning" | "danger" | "info" | "note" | "whatsapp";

const TONES: Record<BadgeTone, string> = {
  neutral: "bg-muted text-fg-secondary",
  success: "bg-success-subtle text-success-fg",
  warning: "bg-warning-subtle text-warning-fg",
  danger: "bg-danger-subtle text-danger-fg",
  info: "bg-info-subtle text-info-fg",
  note: "bg-note-subtle text-note-fg",
  whatsapp: "bg-whatsapp-subtle text-success-fg",
};

export function Badge({
  tone = "neutral",
  className,
  children,
  ...span
}: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1.5 rounded-full px-2 text-xs font-medium whitespace-nowrap",
        TONES[tone],
        className,
      )}
      {...span}
    >
      {children}
    </span>
  );
}

/** A small count bubble, e.g. unread items. */
export function CountBadge({
  count,
  label,
  className,
}: {
  count: number;
  label?: string;
  className?: string;
}) {
  if (count <= 0) return null;
  return (
    <span
      aria-label={label}
      className={cn(
        "bg-danger inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1 text-[11px] leading-none font-semibold text-white tabular-nums",
        className,
      )}
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}
