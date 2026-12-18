"use client";

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

/**
 * State shared by the parts of the app shell: the mobile navigation drawer, the command palette
 * and whether the desktop sidebar is collapsed to an icon rail (remembered in localStorage).
 */
type ShellState = {
  navOpen: boolean;
  setNavOpen: (open: boolean) => void;
  paletteOpen: boolean;
  setPaletteOpen: (open: boolean) => void;
  collapsed: boolean;
  toggleCollapsed: () => void;
};

const ShellContext = createContext<ShellState | null>(null);

export const SIDEBAR_STORAGE_KEY = "cc-sidebar";
const collapseListeners = new Set<() => void>();

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "collapsed";
  } catch {
    return false;
  }
}

function subscribeCollapsed(listener: () => void) {
  collapseListeners.add(listener);
  return () => {
    collapseListeners.delete(listener);
  };
}

export function ShellProvider({ children }: { children: ReactNode }) {
  const [navOpen, setNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const collapsed = useSyncExternalStore(subscribeCollapsed, readCollapsed, () => false);

  const toggleCollapsed = useCallback(() => {
    try {
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, readCollapsed() ? "expanded" : "collapsed");
    } catch {
      // storage blocked: nothing to remember
    }
    collapseListeners.forEach((listener) => listener());
  }, []);

  const value = useMemo(
    () => ({ navOpen, setNavOpen, paletteOpen, setPaletteOpen, collapsed, toggleCollapsed }),
    [navOpen, paletteOpen, collapsed, toggleCollapsed],
  );
  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
}

export function useShell(): ShellState {
  const shell = useContext(ShellContext);
  if (!shell) throw new Error("useShell must be used inside <ShellProvider>");
  return shell;
}
