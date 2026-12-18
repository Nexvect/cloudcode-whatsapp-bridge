"use client";

/**
 * Toasts (Sonner), themed with our tokens. Toasts sit bottom-right, below modals, and never take
 * focus, so they do not hide what the person is working on (WCAG 2.4.11).
 *
 * - `notifyError(error, { title, retry })`: plain-language message (see `describeError`), stays
 *   until dismissed (WCAG 2.2.1), offers Retry when trying again could work, and a small
 *   "Copy reference" for support. The same error twice becomes one toast with a count.
 * - `notifySuccess(message, { undo })`: auto-dismisses; with `undo` it stays 10 s and offers Undo.
 *   A toast is never the only way to recover: the screen keeps its own controls.
 */
import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { Toaster as Sonner, toast } from "sonner";

import { describeError } from "@/lib/api/error-message";
import { useTheme } from "@/lib/theme/use-theme";

export { toast };

export type NotifyErrorOptions = {
  /** What failed, e.g. "Couldn't save the rule". The plain-language reason goes below it. */
  title?: string;
  /** Run the same action again. Shown only when trying again could work. */
  retry?: () => void;
};

export type NotifySuccessOptions = {
  description?: string;
  /** Put the change back. The toast then stays 10 seconds. */
  undo?: () => void;
};

export const UNDO_TOAST_MS = 10_000;

/** How many times each open error toast was raised, so repeats collapse into one. */
const repeats = new Map<string, number>();

function CopyReference({ requestId }: { requestId: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(requestId).then(() => setCopied(true));
      }}
      aria-label={copied ? "Reference copied" : `Copy reference ${requestId} for support`}
      className="text-fg-subtle hover:text-fg-muted mt-1.5 inline-flex items-center gap-1 text-xs underline-offset-2 hover:underline"
    >
      {copied ? (
        <Check aria-hidden="true" className="size-3" />
      ) : (
        <Copy aria-hidden="true" className="size-3" />
      )}
      {copied ? "Reference copied" : "Copy reference"}
    </button>
  );
}

function ErrorBody({ message, requestId }: { message?: string; requestId: string | null }) {
  return (
    <span className="block">
      {message ? <span className="block">{message}</span> : null}
      {requestId ? <CopyReference requestId={requestId} /> : null}
    </span>
  );
}

/** Show an error toast that says what happened and what to do next. */
export function notifyError(error: unknown, options: string | NotifyErrorOptions = {}) {
  const { title, retry } = typeof options === "string" ? { title: options } : options;
  const { message, requestId, retryable } = describeError(error);
  const heading = title ?? message;
  const id = `error:${heading}|${title ? message : ""}`;
  const count = (repeats.get(id) ?? 0) + 1;
  repeats.set(id, count);
  const forget = () => repeats.delete(id);

  return toast.error(count > 1 ? `${heading} (${count} times)` : heading, {
    id,
    description:
      title || requestId ? (
        <ErrorBody message={title ? message : undefined} requestId={requestId} />
      ) : undefined,
    duration: Infinity,
    action: retry && retryable ? { label: "Retry", onClick: () => retry() } : undefined,
    onDismiss: forget,
    onAutoClose: forget,
  });
}

/** Show a success toast, with Undo when the change can be put back. */
export function notifySuccess(message: string, { description, undo }: NotifySuccessOptions = {}) {
  return toast.success(message, {
    description,
    duration: undo ? UNDO_TOAST_MS : undefined,
    action: undo ? { label: "Undo", onClick: () => undo() } : undefined,
  });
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
        closeButtonAriaLabel: "Dismiss",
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
