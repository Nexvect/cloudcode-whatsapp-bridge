import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "@/components/ui/cn";

export function Card({ className, ...div }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("rounded-xl border border-line bg-surface shadow-xs", className)}
      {...div}
    />
  );
}

/** A titled card section, labelled for screen readers by its title. */
export function SectionCard({
  title,
  description,
  actions,
  children,
  className,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section aria-label={title} className={cn("rounded-xl border border-line bg-surface shadow-xs", className)}>
      <header className="flex items-start justify-between gap-4 border-b border-line-subtle px-5 py-4">
        <div>
          <h2 className="text-sm font-semibold text-fg">{title}</h2>
          {description ? <p className="mt-0.5 text-sm text-fg-muted">{description}</p> : null}
        </div>
        {actions}
      </header>
      <div className="p-5">{children}</div>
    </section>
  );
}
