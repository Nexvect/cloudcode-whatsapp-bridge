import { Check } from "lucide-react";

import { cn } from "@/components/ui/cn";

/**
 * Where you are in a multi-step flow. Done steps show a tick, the current one is marked with
 * `aria-current="step"`, and screen readers hear "Step 2 of 4".
 */
export function Stepper({
  steps,
  current,
  label,
  className,
}: {
  steps: string[];
  /** Index of the current step, from 0. */
  current: number;
  label: string;
  className?: string;
}) {
  return (
    <nav aria-label={label} className={className}>
      <ol className="flex flex-wrap items-center gap-x-2 gap-y-2">
        {steps.map((step, index) => {
          const done = index < current;
          const active = index === current;
          return (
            <li key={step} className="flex items-center gap-2">
              <span
                aria-current={active ? "step" : undefined}
                className={cn(
                  "flex items-center gap-2 text-sm",
                  active ? "text-fg font-medium" : done ? "text-fg-secondary" : "text-fg-muted",
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums",
                    done && "bg-success-subtle text-success-fg",
                    active && "bg-fg text-surface",
                    !done && !active && "border-line-strong border",
                  )}
                >
                  {done ? <Check className="size-3.5" /> : index + 1}
                </span>
                <span className="sr-only">
                  Step {index + 1} of {steps.length}
                  {done ? ", done" : ""}:{" "}
                </span>
                {step}
              </span>
              {index < steps.length - 1 ? (
                <span aria-hidden="true" className="bg-line h-px w-6 sm:w-10" />
              ) : null}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
