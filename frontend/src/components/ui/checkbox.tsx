import type { InputHTMLAttributes, ReactNode } from "react";

import { cn } from "@/components/ui/cn";

/** A native checkbox with a label; native keeps FormData and the existing tests working. */
export function Checkbox({
  label,
  className,
  ...input
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { label: ReactNode }) {
  return (
    <label
      className={cn("inline-flex min-h-6 cursor-pointer items-center gap-2 text-sm", className)}
    >
      <input type="checkbox" className="size-4 cursor-pointer rounded" {...input} />
      {label}
    </label>
  );
}

export function Radio({
  label,
  className,
  ...input
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { label: ReactNode }) {
  return (
    <label
      className={cn("inline-flex min-h-6 cursor-pointer items-center gap-2 text-sm", className)}
    >
      <input type="radio" className="size-4 cursor-pointer" {...input} />
      {label}
    </label>
  );
}
