"use client";

/**
 * Commands that a page adds to the ⌘K palette while it is on screen (for example the inbox's
 * "Resolve conversation" or "Find conversation"). A page calls `usePageCommands(commands)`;
 * the palette reads them with `usePageCommandList()`. A small store outside React so the
 * palette, which lives in the shell, needs no provider around every page.
 */
import { useEffect, useSyncExternalStore } from "react";

import type { Command } from "@/components/app-shell/command-palette";

const sources = new Map<symbol, readonly Command[]>();
const listeners = new Set<() => void>();
let snapshot: readonly Command[] = [];

function publish() {
  snapshot = [...sources.values()].flat();
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

const EMPTY: readonly Command[] = [];

export function usePageCommandList(): readonly Command[] {
  return useSyncExternalStore(
    subscribe,
    () => snapshot,
    () => EMPTY,
  );
}

/** Add `commands` to the palette while the calling component is mounted. Memoise the array. */
export function usePageCommands(commands: readonly Command[]) {
  useEffect(() => {
    const id = Symbol("page-commands");
    sources.set(id, commands);
    publish();
    return () => {
      sources.delete(id);
      publish();
    };
  }, [commands]);
}
