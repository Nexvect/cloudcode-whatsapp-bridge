"use client";

/**
 * The box at the top of a form that lists what needs fixing (GOV.UK error summary pattern).
 * Each problem links to its field; following the link moves focus there. When a submit fails,
 * focus moves to the box so keyboard and screen reader users start from the list, and the page
 * title starts with "Error: " so the tab and the announcement say so too.
 */
import { CircleAlert } from "lucide-react";
import { useEffect, useId, useRef, type MouseEvent } from "react";

import type { Problem } from "@/lib/forms/use-form-validation";

export function ErrorSummary({
  problems,
  focusKey = 0,
  title = "Fix these to continue",
}: {
  /** Plain strings (no link) or problems that point at a field. */
  problems: readonly (Problem | string)[];
  /** Changes whenever the box should take focus, for example after a failed submit. */
  focusKey?: number;
  title?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const visible = problems.length > 0;

  useEffect(() => {
    if (focusKey > 0) ref.current?.focus();
  }, [focusKey]);

  useEffect(() => {
    if (!visible || document.title.startsWith("Error: ")) return;
    const original = document.title;
    document.title = `Error: ${original}`;
    return () => {
      if (document.title === `Error: ${original}`) document.title = original;
    };
  }, [visible]);

  if (!visible) return null;

  const goTo = (event: MouseEvent<HTMLAnchorElement>, fieldId: string) => {
    const target = document.getElementById(fieldId);
    if (!target) return;
    event.preventDefault();
    target.scrollIntoView({ block: "center" });
    // A group (like one step of a rule) links by its box; focus its first control instead.
    const control = target.matches("input, select, textarea, button, a[href]")
      ? target
      : target.querySelector<HTMLElement>("input, select, textarea");
    (control ?? target).focus();
  };

  return (
    <div
      ref={ref}
      tabIndex={-1}
      role="alert"
      aria-labelledby={titleId}
      className="border-danger-line bg-danger-subtle text-danger-fg focus-visible:ring-danger/30 rounded-lg border px-4 py-3 text-sm outline-none focus-visible:ring-3"
    >
      <h2 id={titleId} className="flex items-center gap-2 font-semibold">
        <CircleAlert aria-hidden="true" className="size-4 shrink-0" />
        {title}
      </h2>
      <ul className="mt-2 list-disc space-y-1 pl-10">
        {problems.map((problem) => {
          const item = typeof problem === "string" ? { key: problem, message: problem } : problem;
          return (
            <li key={item.key}>
              {item.fieldId ? (
                <a
                  href={`#${item.fieldId}`}
                  onClick={(event) => goTo(event, item.fieldId as string)}
                  className="underline underline-offset-2 hover:no-underline"
                >
                  {item.message}
                </a>
              ) : (
                item.message
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
