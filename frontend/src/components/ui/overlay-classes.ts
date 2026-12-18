import { cn } from "@/components/ui/cn";

/** Shared look and enter/leave transition for floating panels (menus, popovers, tooltips). */
export const floatingPanel = cn(
  "rounded-lg border border-line bg-surface-raised text-fg shadow-lg outline-none",
  "origin-[var(--transform-origin)] transition-[opacity,transform] duration-150 ease-[var(--ease-enter)]",
  "data-[starting-style]:scale-[0.97] data-[starting-style]:opacity-0",
  "data-[ending-style]:scale-[0.98] data-[ending-style]:opacity-0 data-[ending-style]:duration-100",
);

export const backdrop = cn(
  "fixed inset-0 z-50 bg-overlay backdrop-blur-[2px] transition-opacity duration-150",
  "data-[starting-style]:opacity-0 data-[ending-style]:opacity-0",
);
