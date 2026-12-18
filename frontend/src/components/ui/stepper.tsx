import { Check } from "lucide-react";

import { cn } from "@/components/ui/cn";

/**
 * Where you are in a multi-step flow. Done steps show a tick, the current one is marked with
 * `aria-current="step"`, and screen readers hear "Step 2 of 4". With `onSelect`, steps up to
 * `reachable` become buttons, so people can jump back (or, when editing, forward).
 */
export function Stepper({
  steps,
  current,
  label,
  className,
  onSelect,
  reachable = current,
}: {
  steps: string[];
  /** Index of the current step, from 0. */
  current: number;
  label: string;
  className?: string;
  onSelect?: (index: number) => void;
  /** The furthest step `onSelect` may jump to. Defaults to the current one. */
  reachable?: number;
}) {
  return (
    <nav aria-label={label} className={className}>
      <ol className="flex flex-wrap items-center gap-x-2 gap-y-2">
        {steps.map((step, index) => {
          const done = index < current;
          const active = index === current;
          const selectable = Boolean(onSelect) && !active && index <= reachable;
          const Item = selectable ? "button" : "span";
          return (
            <li key={step} className="flex items-center gap-2">
              <Item
                {...(selectable
                  ? { type: "button" as const, onClick: () => onSelect?.(index) }
                  : {})}
                aria-current={active ? "step" : undefined}
                className={cn(
                  "flex items-center gap-2 rounded text-sm",
                  active ? "text-fg font-medium" : done ? "text-fg-secondary" : "text-fg-muted",
                  selectable && "hover:text-fg cursor-pointer underline-offset-4 hover:underline",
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
              </Item>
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
