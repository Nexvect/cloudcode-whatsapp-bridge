import type { HTMLAttributes } from "react";

import { cn } from "@/components/ui/cn";

export type BadgeTone = "neutral" | "success" | "warning" | "danger" | "info" | "note" | "whatsapp";

const TONES: Record<BadgeTone, { badge: string; dot: string }> = {
  neutral: { badge: "bg-muted text-fg-secondary", dot: "bg-fg-subtle" },
  success: { badge: "bg-success-subtle text-success-fg", dot: "bg-success" },
  warning: { badge: "bg-warning-subtle text-warning-fg", dot: "bg-warning" },
  danger: { badge: "bg-danger-subtle text-danger-fg", dot: "bg-danger" },
  info: { badge: "bg-info-subtle text-info-fg", dot: "bg-info" },
  note: { badge: "bg-note-subtle text-note-fg", dot: "bg-note" },
  whatsapp: { badge: "bg-whatsapp-subtle text-success-fg", dot: "bg-whatsapp" },
};

export function Badge({
  tone = "neutral",
  dot = false,
  className,
  children,
  ...span
}: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone; dot?: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1.5 rounded-full px-2 text-xs font-medium whitespace-nowrap",
        TONES[tone].badge,
        className,
      )}
      {...span}
    >
      {dot ? (
        <span aria-hidden="true" className={cn("size-1.5 rounded-full", TONES[tone].dot)} />
      ) : null}
      {children}
    </span>
  );
}

/** A small count bubble, e.g. unread items. */
export function CountBadge({ count, label }: { count: number; label?: string }) {
  if (count <= 0) return null;
  return (
    <span
      aria-label={label}
      className="inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-danger px-1 text-[11px] leading-none font-semibold text-white tabular-nums"
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}
