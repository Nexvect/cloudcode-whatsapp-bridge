"use client";

import { Menu as BaseMenu } from "@base-ui/react/menu";
import { Check } from "lucide-react";
import type { ReactElement, ReactNode } from "react";

import { cn } from "@/components/ui/cn";
import { floatingPanel } from "@/components/ui/overlay-classes";

/** A dropdown menu: a trigger element and a list of items. */
export function Menu({
  trigger,
  children,
  align = "end",
  side = "bottom",
  className,
}: {
  trigger: ReactElement;
  children: ReactNode;
  align?: "start" | "center" | "end";
  side?: "top" | "bottom" | "left" | "right";
  className?: string;
}) {
  return (
    <BaseMenu.Root>
      <BaseMenu.Trigger render={trigger} />
      <BaseMenu.Portal>
        <BaseMenu.Positioner align={align} side={side} sideOffset={6} className="z-50">
          <BaseMenu.Popup className={cn(floatingPanel, "min-w-48 p-1", className)}>
            {children}
          </BaseMenu.Popup>
        </BaseMenu.Positioner>
      </BaseMenu.Portal>
    </BaseMenu.Root>
  );
}

const itemClasses = cn(
  "flex min-h-8 cursor-default items-center gap-2 rounded-md px-2 text-ui text-fg-secondary outline-none select-none",
  "data-[highlighted]:bg-muted data-[highlighted]:text-fg data-[disabled]:opacity-50",
  "[&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-fg-muted",
);

export function MenuItem({
  children,
  onClick,
  disabled,
  tone,
}: {
  children: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  tone?: "danger";
}) {
  return (
    <BaseMenu.Item
      onClick={onClick}
      disabled={disabled}
      className={cn(itemClasses, tone === "danger" && "text-danger-fg [&_svg]:text-danger-fg")}
    >
      {children}
    </BaseMenu.Item>
  );
}

/** A menu item that navigates; `render` lets it be a Next.js <Link>. */
export function MenuLinkItem({ render, children }: { render: ReactElement; children: ReactNode }) {
  return (
    <BaseMenu.LinkItem render={render} className={itemClasses}>
      {children}
    </BaseMenu.LinkItem>
  );
}

export function MenuRadioGroup({
  value,
  onValueChange,
  children,
}: {
  value: string;
  onValueChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <BaseMenu.RadioGroup
      value={value}
      onValueChange={(next: unknown) => onValueChange(String(next))}
    >
      {children}
    </BaseMenu.RadioGroup>
  );
}

export function MenuRadioItem({ value, children }: { value: string; children: ReactNode }) {
  return (
    <BaseMenu.RadioItem value={value} className={itemClasses} closeOnClick>
      <span className="flex size-4 items-center justify-center">
        <BaseMenu.RadioItemIndicator>
          <Check aria-hidden="true" />
        </BaseMenu.RadioItemIndicator>
      </span>
      {children}
    </BaseMenu.RadioItem>
  );
}

export function MenuLabel({ children }: { children: ReactNode }) {
  return (
    <div className="text-fg-subtle px-2 pt-1.5 pb-1 text-[11px] font-semibold tracking-wide uppercase">
      {children}
    </div>
  );
}

export function MenuGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <BaseMenu.Group>
      <BaseMenu.GroupLabel className="text-fg-subtle px-2 pt-1.5 pb-1 text-[11px] font-semibold tracking-wide uppercase">
        {label}
      </BaseMenu.GroupLabel>
      {children}
    </BaseMenu.Group>
  );
}

export function MenuSeparator() {
  return <BaseMenu.Separator className="bg-line-subtle mx-1 my-1 h-px" />;
}
