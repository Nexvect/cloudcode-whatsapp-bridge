import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/components/ui/cn";

export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
  className,
}: {
  icon?: LucideIcon;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "border-line flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-12 text-center",
        className,
      )}
    >
      {Icon ? (
        <span className="bg-muted text-fg-muted mb-3 flex size-10 items-center justify-center rounded-full">
          <Icon aria-hidden="true" className="size-5" />
        </span>
      ) : null}
      <p className="text-fg text-sm font-medium">{title}</p>
      {children ? <div className="text-fg-muted mt-1 max-w-sm text-sm">{children}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}
