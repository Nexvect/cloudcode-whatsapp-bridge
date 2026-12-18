"use client";

import { Dialog as BaseDialog } from "@base-ui/react/dialog";
import { X } from "lucide-react";
import type { ReactNode, RefObject } from "react";

import { buttonClasses } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { backdrop } from "@/components/ui/overlay-classes";

type DialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  className?: string;
  initialFocus?: RefObject<HTMLElement | null>;
};

/** A centred modal dialog with a title, optional description, body and footer. */
export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  className,
  initialFocus,
}: DialogProps) {
  return (
    <BaseDialog.Root open={open} onOpenChange={(next) => onOpenChange(next)}>
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className={backdrop} />
        <BaseDialog.Popup
          initialFocus={initialFocus}
          className={cn(
            "fixed top-1/2 left-1/2 z-50 w-[min(32rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2",
            "border-line bg-surface-raised text-fg rounded-xl border p-6 shadow-lg outline-none",
            "transition-[opacity,transform] duration-150 ease-[var(--ease-enter)]",
            "data-[ending-style]:scale-[0.98] data-[ending-style]:opacity-0 data-[starting-style]:scale-[0.97] data-[starting-style]:opacity-0",
            className,
          )}
        >
          <BaseDialog.Title className="pr-8 text-base font-semibold">{title}</BaseDialog.Title>
          {description ? (
            <BaseDialog.Description className="text-fg-muted mt-1.5 text-sm">
              {description}
            </BaseDialog.Description>
          ) : null}
          {children ? <div className="mt-4">{children}</div> : null}
          {footer ? <div className="mt-6 flex justify-end gap-2">{footer}</div> : null}
          <BaseDialog.Close
            aria-label="Close"
            className={buttonClasses({
              variant: "ghost",
              size: "icon-sm",
              className: "absolute top-4 right-4",
            })}
          >
            <X aria-hidden="true" />
          </BaseDialog.Close>
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}

/** A panel that slides in from the side (navigation drawer on small screens, detail panels). */
export function Sheet({
  open,
  onOpenChange,
  title,
  side = "left",
  children,
  className,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  side?: "left" | "right";
  children: ReactNode;
  className?: string;
}) {
  return (
    <BaseDialog.Root open={open} onOpenChange={(next) => onOpenChange(next)}>
      <BaseDialog.Portal>
        <BaseDialog.Backdrop className={backdrop} />
        <BaseDialog.Popup
          className={cn(
            "bg-sidebar fixed inset-y-0 z-50 flex w-[min(18rem,calc(100vw-3rem))] flex-col shadow-lg outline-none",
            "transition-transform duration-200 ease-[var(--ease-enter)] data-[ending-style]:duration-150",
            side === "left"
              ? "border-line left-0 border-r data-[ending-style]:-translate-x-full data-[starting-style]:-translate-x-full"
              : "border-line right-0 border-l data-[ending-style]:translate-x-full data-[starting-style]:translate-x-full",
            className,
          )}
        >
          <BaseDialog.Title className="sr-only">{title}</BaseDialog.Title>
          {children}
        </BaseDialog.Popup>
      </BaseDialog.Portal>
    </BaseDialog.Root>
  );
}

export const DialogClose = BaseDialog.Close;
