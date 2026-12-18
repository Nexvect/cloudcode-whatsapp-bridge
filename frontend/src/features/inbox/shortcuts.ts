"use client";

/**
 * Inbox keyboard shortcuts. Single keys, so they are off while typing in a field, while a menu
 * or dialog is open, and when a modifier (⌘, Ctrl, Alt) is held. The `?` sheet lists them.
 */
import { useEffect, useRef } from "react";

export type InboxShortcut =
  | "next"
  | "previous"
  | "reply"
  | "note"
  | "assign"
  | "resolve"
  | "reopen"
  | "toggleList"
  | "toggleDetails"
  | "help";

export const SHORTCUTS: { keys: string[]; action: InboxShortcut; label: string }[] = [
  { keys: ["J"], action: "next", label: "Next conversation" },
  { keys: ["K"], action: "previous", label: "Previous conversation" },
  { keys: ["R"], action: "reply", label: "Reply" },
  { keys: ["N"], action: "note", label: "Write an internal note" },
  { keys: ["A"], action: "assign", label: "Assign" },
  { keys: ["E"], action: "resolve", label: "Resolve" },
  { keys: ["Shift", "E"], action: "reopen", label: "Reopen" },
  { keys: ["["], action: "toggleList", label: "Show or hide the conversation list" },
  { keys: ["]"], action: "toggleDetails", label: "Show or hide the details panel" },
  { keys: ["?"], action: "help", label: "Show these shortcuts" },
];

/** Which shortcut a key press means, or null. Exported for tests. */
export function shortcutFor(event: Pick<KeyboardEvent, "key" | "shiftKey">): InboxShortcut | null {
  switch (event.key) {
    case "j":
      return "next";
    case "k":
      return "previous";
    case "r":
      return "reply";
    case "n":
      return "note";
    case "a":
      return "assign";
    case "e":
      return "resolve";
    case "E":
      return event.shiftKey ? "reopen" : null;
    case "[":
      return "toggleList";
    case "]":
      return "toggleDetails";
    case "?":
      return "help";
    default:
      return null;
  }
}

/** True when the key press belongs to something else: a field, an open menu or dialog. */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  if (target.closest("input, textarea, select, [role='combobox'], [role='textbox']")) return true;
  return (
    target.closest("[role='dialog'], [role='alertdialog'], [role='menu'], [role='listbox']") !==
    null
  );
}

export function useInboxShortcuts(handlers: Partial<Record<InboxShortcut, () => void>>) {
  // Read the latest handlers without re-adding the listener on every render.
  const latest = useRef(handlers);
  useEffect(() => {
    latest.current = handlers;
  });

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (isTypingTarget(event.target)) return;
      // A modal is open (its focus trap may sit on the backdrop): leave the keys to it.
      if (document.querySelector("[role='dialog'][aria-modal='true'], [role='alertdialog']"))
        return;
      const action = shortcutFor(event);
      const handler = action ? latest.current[action] : undefined;
      if (!handler) return;
      event.preventDefault();
      handler();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
}
