"use client";

/**
 * Toasts (Sonner), themed with our tokens. Use `toast.success("Saved")`, `toast.error(…)` or
 * `notifyError(error)` from anywhere. Toasts sit bottom-right, below modals, and never take
 * focus, so they do not hide what the person is working on (WCAG 2.4.11).
 */
import { Toaster as Sonner, toast } from "sonner";

import { errorMessage } from "@/lib/api/error-message";
import { useTheme } from "@/lib/theme/use-theme";

export { toast };

export function notifyError(error: unknown, title?: string) {
  return title
    ? toast.error(title, { description: errorMessage(error) })
    : toast.error(errorMessage(error));
}

export function Toaster() {
  const { resolved } = useTheme();
  return (
    <Sonner
      theme={resolved}
      position="bottom-right"
      closeButton
      gap={8}
      toastOptions={{
        classNames: {
          toast:
            "!rounded-lg !border !border-line !bg-surface-raised !text-fg !shadow-lg !font-sans !text-sm",
          description: "!text-fg-muted",
          actionButton: "!bg-accent !text-on-accent !rounded-md !font-medium",
          cancelButton: "!bg-muted !text-fg !rounded-md",
          closeButton: "!bg-surface-raised !border-line !text-fg-muted",
          success: "[&_[data-icon]]:!text-success",
          error: "[&_[data-icon]]:!text-danger",
          warning: "[&_[data-icon]]:!text-warning",
          info: "[&_[data-icon]]:!text-info",
        },
      }}
    />
  );
}
