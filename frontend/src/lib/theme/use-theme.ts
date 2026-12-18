"use client";

import { useSyncExternalStore } from "react";

import {
  getServerThemeSnapshot,
  getThemeSnapshot,
  setThemePreference,
  subscribeTheme,
  toggleTheme,
} from "@/lib/theme/theme";

export function useTheme() {
  const { preference, resolved } = useSyncExternalStore(
    subscribeTheme,
    getThemeSnapshot,
    getServerThemeSnapshot,
  );
  return { preference, resolved, setPreference: setThemePreference, toggle: toggleTheme };
}
