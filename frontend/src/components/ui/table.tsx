import type { HTMLAttributes, TdHTMLAttributes, ThHTMLAttributes } from "react";

import { cn } from "@/components/ui/cn";

/** Table shell: a bordered, scrollable frame with a sticky header. */
export function Table({ className, ...table }: HTMLAttributes<HTMLTableElement>) {
  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-surface">
      <table className={cn("w-full text-left text-sm", className)} {...table} />
    </div>
  );
}

export function THead({ className, ...thead }: HTMLAttributes<HTMLTableSectionElement>) {
  return (
    <thead
      className={cn("sticky top-0 border-b border-line bg-subtle text-xs text-fg-muted", className)}
      {...thead}
    />
  );
}

export function TH({ className, ...th }: ThHTMLAttributes<HTMLTableCellElement>) {
  return <th className={cn("px-3 py-2 font-medium", className)} {...th} />;
}

export function TR({ className, ...tr }: HTMLAttributes<HTMLTableRowElement>) {
  return (
    <tr
      className={cn("border-b border-line-subtle last:border-0 hover:bg-subtle/60", className)}
      {...tr}
    />
  );
}

export function TD({ className, ...td }: TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("px-3 py-2.5 align-middle", className)} {...td} />;
}
