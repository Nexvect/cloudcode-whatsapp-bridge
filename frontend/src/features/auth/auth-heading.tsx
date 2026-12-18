import type { ReactNode } from "react";

/** The big title and one line under it at the top of every sign-in page. */
export function AuthHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="space-y-2">
      <h1 className="text-fg text-3xl font-semibold tracking-tight">{title}</h1>
      {children ? <p className="text-fg-muted text-sm leading-relaxed">{children}</p> : null}
    </div>
  );
}
