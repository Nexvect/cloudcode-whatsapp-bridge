import type { HTMLAttributes, TdHTMLAttributes, ThHTMLAttributes } from "react";

import { cn } from "@/components/ui/cn";

/** Table shell: a bordered, scrollable frame with a sticky header. */
export function Table({ className, ...table }: HTMLAttributes<HTMLTableElement>) {
  return (
    <div className="border-line bg-surface overflow-x-auto rounded-xl border">
      <table className={cn("w-full text-left text-sm", className)} {...table} />
    </div>
  );
}

export function THead({ className, ...thead }: HTMLAttributes<HTMLTableSectionElement>) {
  return (
    <thead
      className={cn("border-line bg-subtle text-fg-muted sticky top-0 border-b text-xs", className)}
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
      className={cn("border-line-subtle hover:bg-subtle/60 border-b last:border-0", className)}
      {...tr}
    />
  );
}

export function TD({ className, ...td }: TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("px-3 py-2.5 align-middle", className)} {...td} />;
}
