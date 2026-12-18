import { cn } from "@/components/ui/cn";

/** A small ring spinner. Decorative: the busy element carries `aria-busy` or a status label. */
export function Spinner({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-block size-4 animate-spin rounded-full border-2 border-current border-r-transparent opacity-80",
        className,
      )}
    />
  );
}
