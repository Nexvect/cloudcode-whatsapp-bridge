"use client";

import { Tooltip as BaseTooltip } from "@base-ui/react/tooltip";
import type { ReactElement, ReactNode } from "react";

import { cn } from "@/components/ui/cn";

export const TooltipProvider = BaseTooltip.Provider;

/**
 * A short text hint on hover and keyboard focus. The trigger keeps its own accessible name;
 * the tooltip only repeats or adds a little to it.
 */
export function Tooltip({
  content,
  side = "top",
  disabled = false,
  children,
}: {
  content: ReactNode;
  side?: "top" | "bottom" | "left" | "right";
  /** Keep the trigger as it is but show no tooltip (e.g. while its label is visible). */
  disabled?: boolean;
  children: ReactElement;
}) {
  return (
    <BaseTooltip.Root disabled={disabled}>
      <BaseTooltip.Trigger render={children} delay={400} />
      <BaseTooltip.Portal>
        <BaseTooltip.Positioner side={side} sideOffset={6} className="z-[60]">
          <BaseTooltip.Popup
            className={cn(
              "bg-inverse text-on-inverse rounded-md px-2 py-1 text-xs font-medium shadow-md",
              "origin-[var(--transform-origin)] transition-[opacity,transform] duration-100",
              "data-[ending-style]:opacity-0 data-[starting-style]:scale-95 data-[starting-style]:opacity-0",
            )}
          >
            {content}
          </BaseTooltip.Popup>
        </BaseTooltip.Positioner>
      </BaseTooltip.Portal>
    </BaseTooltip.Root>
  );
}
