import type { ReactNode } from "react";

/**
 * The top of every sign-in page: a small label that says what CloudCode is, the big title and
 * one line under it.
 */
export function AuthHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="space-y-3">
      <p className="border-line bg-surface text-fg-secondary inline-flex items-center gap-2 rounded-full border py-1 pr-3 pl-2 text-xs font-medium shadow-xs">
        <span className="bg-whatsapp ring-whatsapp-subtle size-2 rounded-full ring-4" />
        Team inbox for WhatsApp Business
      </p>
      <h1 className="text-fg text-[2.5rem] leading-[1.1] font-semibold tracking-tight">{title}</h1>
      {children ? (
        <p className="text-fg-muted text-[0.9375rem] leading-relaxed text-pretty">{children}</p>
      ) : null}
    </div>
  );
}
