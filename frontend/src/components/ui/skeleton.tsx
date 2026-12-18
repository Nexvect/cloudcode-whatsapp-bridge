import { cn } from "@/components/ui/cn";

/** A grey placeholder shaped like the content that is loading. Decorative. */
export function Skeleton({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn("animate-shimmer bg-muted block rounded-md", className)}
    />
  );
}

/** A few skeleton rows, for lists and tables. */
export function SkeletonRows({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <span aria-hidden="true" className={cn("block space-y-3", className)}>
      {Array.from({ length: rows }, (_, index) => (
        <span key={index} className="flex items-center gap-3">
          <Skeleton className="size-8 rounded-full" />
          <span className="block flex-1 space-y-1.5">
            <Skeleton className="h-3 w-1/3" />
            <Skeleton className="h-3 w-2/3" />
          </span>
        </span>
      ))}
    </span>
  );
}
