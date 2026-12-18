"use client";

import { Switch as BaseSwitch } from "@base-ui/react/switch";

import { cn } from "@/components/ui/cn";

type SwitchProps = {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  "aria-label"?: string;
  id?: string;
  disabled?: boolean;
  className?: string;
};

export function Switch({ checked, onCheckedChange, className, ...rest }: SwitchProps) {
  return (
    <BaseSwitch.Root
      checked={checked}
      onCheckedChange={(next) => onCheckedChange(next)}
      className={cn(
        "bg-line-strong relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border border-transparent p-0.5",
        "data-[checked]:bg-accent transition-colors duration-150 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-50",
        className,
      )}
      {...rest}
    >
      <BaseSwitch.Thumb className="dark:data-[checked]:bg-on-accent size-4 rounded-full bg-white shadow-sm transition-transform duration-150 ease-[var(--ease-enter)] data-[checked]:translate-x-4" />
    </BaseSwitch.Root>
  );
}
