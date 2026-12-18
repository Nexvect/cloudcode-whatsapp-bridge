"use client";

/**
 * Confirmation dialogs that replace `window.confirm()`.
 *
 *   const confirm = useConfirm();
 *   if (await confirm({ title: 'Delete the rule "Welcome"?', confirmLabel: "Delete rule",
 *                       tone: "danger" })) { … }
 *
 * The dialog names the item and the outcome, and the confirm button says what it does
 * ("Delete rule", not "OK"). Focus starts on Cancel, so Enter never destroys anything by
 * accident. Escape and clicking outside mean "no".
 */
import { AlertDialog } from "@base-ui/react/alert-dialog";
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { backdrop } from "@/components/ui/overlay-classes";

export type ConfirmOptions = {
  title: string;
  description?: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  tone?: "danger" | "default";
};

type Request = ConfirmOptions & { resolve: (ok: boolean) => void };

const ConfirmContext = createContext<((options: ConfirmOptions) => Promise<boolean>) | null>(null);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [request, setRequest] = useState<Request | null>(null);
  const [open, setOpen] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);

  const confirm = useCallback(
    (options: ConfirmOptions) =>
      new Promise<boolean>((resolve) => {
        setRequest({ ...options, resolve });
        setOpen(true);
      }),
    [],
  );

  const settle = (ok: boolean) => {
    request?.resolve(ok);
    setOpen(false);
  };

  const value = useMemo(() => confirm, [confirm]);
  return (
    <ConfirmContext.Provider value={value}>
      {children}
      <AlertDialog.Root
        open={open}
        onOpenChange={(next) => {
          if (!next) settle(false);
        }}
        onOpenChangeComplete={(next) => {
          if (!next) setRequest(null);
        }}
      >
        <AlertDialog.Portal>
          <AlertDialog.Backdrop className={backdrop} />
          <AlertDialog.Popup
            initialFocus={cancelRef}
            className={cn(
              "fixed top-1/2 left-1/2 z-50 w-[min(28rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2",
              "border-line bg-surface-raised text-fg rounded-xl border p-6 shadow-lg outline-none",
              "transition-[opacity,transform] duration-150 ease-[var(--ease-enter)]",
              "data-[ending-style]:opacity-0 data-[starting-style]:scale-[0.97] data-[starting-style]:opacity-0",
            )}
          >
            <AlertDialog.Title className="text-base font-semibold">
              {request?.title}
            </AlertDialog.Title>
            {request?.description ? (
              <AlertDialog.Description className="text-fg-muted mt-2 text-sm">
                {request.description}
              </AlertDialog.Description>
            ) : null}
            <div className="mt-6 flex justify-end gap-2">
              <Button ref={cancelRef} variant="secondary" onClick={() => settle(false)}>
                {request?.cancelLabel ?? "Cancel"}
              </Button>
              <Button
                variant={request?.tone === "danger" ? "danger-solid" : "primary"}
                onClick={() => settle(true)}
              >
                {request?.confirmLabel}
              </Button>
            </div>
          </AlertDialog.Popup>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </ConfirmContext.Provider>
  );
}

export function useConfirm(): (options: ConfirmOptions) => Promise<boolean> {
  const confirm = useContext(ConfirmContext);
  if (!confirm) throw new Error("useConfirm must be used inside <ConfirmProvider>");
  return confirm;
}
