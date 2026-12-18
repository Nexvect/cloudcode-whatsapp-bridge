"use client";

/**
 * Warns before half-finished work is lost.
 *
 *   useUnsavedChanges(isDirty);
 *
 * - Closing or reloading the tab: the browser's own "Leave site?" prompt (`beforeunload`).
 * - Following a link inside the app: our confirm dialog, then the navigation if they agree.
 *
 * Links that open elsewhere (new tab, modifier keys, downloads, other sites) are left alone,
 * because nothing on this page is lost.
 */
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";

import { useConfirm } from "@/components/ui/confirm";

export const LEAVE_TITLE = "Leave without saving?";

export function useUnsavedChanges(dirty: boolean) {
  const router = useRouter();
  const confirm = useConfirm();
  const dirtyRef = useRef(dirty);
  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      // Older browsers need returnValue set to show the prompt.
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  useEffect(() => {
    if (!dirty) return;
    const onClick = (event: MouseEvent) => {
      const href = internalHref(event);
      if (!href) return;
      event.preventDefault();
      // Only one guard asks, even when several sections of a page have unsaved changes.
      event.stopImmediatePropagation();
      void confirm({
        title: LEAVE_TITLE,
        description: "Your changes on this page haven't been saved, and they'll be lost.",
        confirmLabel: "Leave without saving",
        cancelLabel: "Keep editing",
        tone: "danger",
      }).then((leave) => {
        if (!leave) return;
        dirtyRef.current = false;
        router.push(href);
      });
    };
    // Capture phase, so the guard runs before Next's link handler.
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, [dirty, confirm, router]);
}

/** The in-app path a click would navigate to, or null when the click doesn't leave the page. */
export function internalHref(event: MouseEvent): string | null {
  if (event.defaultPrevented || event.button !== 0) return null;
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return null;
  const anchor = (event.target as Element | null)?.closest?.("a[href]");
  if (!(anchor instanceof HTMLAnchorElement)) return null;
  if (anchor.target && anchor.target !== "_self") return null;
  if (anchor.hasAttribute("download")) return null;
  const url = new URL(anchor.href, window.location.href);
  if (url.origin !== window.location.origin) return null;
  const here = new URL(window.location.href);
  // A link to a spot on this same page (like the error summary's) doesn't leave it.
  if (url.pathname === here.pathname && url.search === here.search) return null;
  return url.pathname + url.search + url.hash;
}
