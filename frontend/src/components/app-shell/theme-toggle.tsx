"use client";

import { Moon, Sun } from "lucide-react";

import { buttonClasses } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { Tooltip } from "@/components/ui/tooltip";
import { useTheme } from "@/lib/theme/use-theme";

/**
 * The corner light/dark switch. Pressing it sweeps the new theme in diagonally from the
 * top-right corner to the bottom-left (see `setThemePreference`). Both icons are always in the
 * DOM and cross-fade with a small turn, so the button itself never jumps.
 */
export function ThemeToggle({ className }: { className?: string }) {
  const { resolved, toggle } = useTheme();
  const next = resolved === "dark" ? "light" : "dark";
  const label = `Switch to ${next} theme`;

  return (
    <Tooltip content={label} side="bottom">
      <button
        type="button"
        aria-label={label}
        onClick={toggle}
        className={cn(buttonClasses({ variant: "ghost", size: "icon" }), "relative", className)}
      >
        <Sun
          aria-hidden="true"
          className="absolute transition-[opacity,transform] duration-300 ease-[var(--ease-enter)] dark:rotate-90 dark:scale-50 dark:opacity-0"
        />
        <Moon
          aria-hidden="true"
          className="absolute -rotate-90 scale-50 opacity-0 transition-[opacity,transform] duration-300 ease-[var(--ease-enter)] dark:rotate-0 dark:scale-100 dark:opacity-100"
        />
      </button>
    </Tooltip>
  );
}
