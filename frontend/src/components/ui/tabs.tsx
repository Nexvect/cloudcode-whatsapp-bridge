"use client";

import { Tabs as BaseTabs } from "@base-ui/react/tabs";
import type { ReactNode } from "react";

import { cn } from "@/components/ui/cn";

/** Underlined tabs with a sliding indicator. */
export function Tabs({
  value,
  onValueChange,
  items,
  label,
  children,
  className,
}: {
  value: string;
  onValueChange: (value: string) => void;
  items: { value: string; label: ReactNode }[];
  label: string;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <BaseTabs.Root
      value={value}
      onValueChange={(next) => onValueChange(String(next))}
      className={className}
    >
      <BaseTabs.List aria-label={label} className="border-line relative flex gap-1 border-b">
        {items.map((item) => (
          <BaseTabs.Tab
            key={item.value}
            value={item.value}
            className={cn(
              "text-fg-muted h-9 cursor-pointer px-3 text-sm font-medium transition-colors duration-150",
              "hover:text-fg data-[active]:text-fg",
            )}
          >
            {item.label}
          </BaseTabs.Tab>
        ))}
        <BaseTabs.Indicator className="bg-fg absolute bottom-[-1px] left-0 h-0.5 w-[var(--active-tab-width)] translate-x-[var(--active-tab-left)] rounded-full transition-[translate,width] duration-200 ease-[var(--ease-enter)]" />
      </BaseTabs.List>
      {children}
    </BaseTabs.Root>
  );
}

export function TabPanel({ value, children }: { value: string; children: ReactNode }) {
  return (
    <BaseTabs.Panel value={value} className="pt-4 outline-none">
      {children}
    </BaseTabs.Panel>
  );
}
