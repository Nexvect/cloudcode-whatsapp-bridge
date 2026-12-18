"use client";

import { Popover as BasePopover } from "@base-ui/react/popover";
import type { ReactElement, ReactNode } from "react";

import { cn } from "@/components/ui/cn";
import { floatingPanel } from "@/components/ui/overlay-classes";

export function Popover({
  trigger,
  children,
  align = "end",
  open,
  onOpenChange,
  className,
  title,
}: {
  trigger: ReactElement;
  children: ReactNode;
  align?: "start" | "center" | "end";
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  className?: string;
  /** Accessible title of the panel (visually hidden). */
  title?: string;
}) {
  return (
    <BasePopover.Root
      open={open}
      onOpenChange={onOpenChange ? (next) => onOpenChange(next) : undefined}
    >
      <BasePopover.Trigger render={trigger} />
      <BasePopover.Portal>
        <BasePopover.Positioner align={align} sideOffset={8} className="z-50">
          <BasePopover.Popup className={cn(floatingPanel, "w-80", className)}>
            {title ? <BasePopover.Title className="sr-only">{title}</BasePopover.Title> : null}
            {children}
          </BasePopover.Popup>
        </BasePopover.Positioner>
      </BasePopover.Portal>
    </BasePopover.Root>
  );
}

export const PopoverClose = BasePopover.Close;
