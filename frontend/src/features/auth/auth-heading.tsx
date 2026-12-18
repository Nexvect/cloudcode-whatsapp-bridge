import type { ReactNode } from "react";

/** The top of every sign-in page: the big title and one line under it. */
export function AuthHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="space-y-3">
      <h1 className="text-fg text-[2.5rem] leading-[1.1] font-semibold tracking-tight">{title}</h1>
      {children ? (
        <p className="text-fg-muted text-[0.9375rem] leading-relaxed text-pretty">{children}</p>
      ) : null}
    </div>
  );
}
