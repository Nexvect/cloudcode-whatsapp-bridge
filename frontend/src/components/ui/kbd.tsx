import type { ReactNode } from "react";

import { cn } from "@/components/ui/cn";

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        "border-line bg-subtle text-fg-muted inline-flex h-5 min-w-5 items-center justify-center rounded border px-1 font-sans text-[11px] font-medium",
        className,
      )}
    >
      {children}
    </kbd>
  );
}
