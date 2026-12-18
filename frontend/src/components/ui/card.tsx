import type { HTMLAttributes, ReactNode } from "react";

import { cn } from "@/components/ui/cn";

export function Card({ className, ...div }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cn("border-line bg-surface rounded-xl border shadow-xs", className)} {...div} />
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
    <section
      aria-label={title}
      className={cn("border-line bg-surface rounded-xl border shadow-xs", className)}
    >
      <header className="border-line-subtle flex items-start justify-between gap-4 border-b px-5 py-4">
        <div>
          <h2 className="text-fg text-sm font-semibold">{title}</h2>
          {description ? <p className="text-fg-muted mt-0.5 text-sm">{description}</p> : null}
        </div>
        {actions}
      </header>
      <div className="p-5">{children}</div>
    </section>
  );
}
