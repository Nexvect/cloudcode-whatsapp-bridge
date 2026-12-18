import type { HTMLAttributes, TdHTMLAttributes, ThHTMLAttributes } from "react";

import { cn } from "@/components/ui/cn";
import { Skeleton } from "@/components/ui/skeleton";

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

/** Placeholder rows shaped like the table, while the first page loads. */
export function SkeletonTableRows({ columns, rows = 6 }: { columns: number; rows?: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, row) => (
        <tr key={row} aria-hidden="true" className="border-line-subtle border-b last:border-0">
          {Array.from({ length: columns }, (_, column) => (
            <td key={column} className={cn("px-3 py-3", column > 1 && "hidden sm:table-cell")}>
              <Skeleton className={column === 0 ? "h-4 w-36" : "h-3 w-20"} />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}
