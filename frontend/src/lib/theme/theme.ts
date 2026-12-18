/**
 * Light and dark mode.
 *
 *   preference ("light" | "dark" | "system", saved in localStorage)
 *        │
 *        ▼  "system" follows the operating system (prefers-color-scheme), live
 *   resolved theme ("light" | "dark")
 *        │
 *        ▼
 *   <html class="dark"> + color-scheme  ──►  CSS tokens in globals.css switch
 *
 * The same rules run twice: once as a tiny inline script in <head> (THEME_INIT_SCRIPT) so the
 * first paint already has the right theme (no white flash in dark mode), and then here in
 * React for every later change.
 */
import { flushSync } from "react-dom";

export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "cc-theme";

/** Runs before the first paint. Keep it in sync with `resolveTheme` + `applyTheme` below. */
export const THEME_INIT_SCRIPT = `(function(){try{var p=localStorage.getItem("${THEME_STORAGE_KEY}");var d=p==="dark"||(p!=="light"&&window.matchMedia("(prefers-color-scheme: dark)").matches);var r=document.documentElement;r.classList.toggle("dark",d);r.style.colorScheme=d?"dark":"light";}catch(e){}})();`;

export function isThemePreference(value: unknown): value is ThemePreference {
  return value === "light" || value === "dark" || value === "system";
}

export function resolveTheme(preference: ThemePreference, systemDark: boolean): ResolvedTheme {
  if (preference === "system") return systemDark ? "dark" : "light";
  return preference;
}

function systemPrefersDark(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-color-scheme: dark)").matches
    : false;
}

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
    : false;
}

function readPreference(): ThemePreference {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isThemePreference(stored) ? stored : "system";
  } catch {
    return "system"; // storage blocked (private mode, policy): follow the system
  }
}

function applyTheme(theme: ResolvedTheme) {
  const root = document.documentElement;
  root.classList.toggle("dark", theme === "dark");
  root.style.colorScheme = theme;
}

// --- a tiny store, read with useSyncExternalStore -------------------------------------------

type State = { preference: ThemePreference; resolved: ResolvedTheme };

const SERVER_STATE: State = { preference: "system", resolved: "light" };
let state: State | null = null;
const listeners = new Set<() => void>();

function current(): State {
  if (state === null) {
    const preference = readPreference();
    state = { preference, resolved: resolveTheme(preference, systemPrefersDark()) };
  }
  return state;
}

function setState(next: State) {
  state = next;
  applyTheme(next.resolved);
  listeners.forEach((listener) => listener());
}

export function getThemeSnapshot(): State {
  return current();
}

export function getServerThemeSnapshot(): State {
  return SERVER_STATE;
}

export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener);
  // While the preference is "system", follow the OS when it changes (e.g. sunset on macOS).
  const media =
    typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)")
      : null;
  const onSystemChange = () => {
    const { preference } = current();
    if (preference === "system") setState({ preference, resolved: resolveTheme(preference, systemPrefersDark()) });
  };
  // Another tab changed the preference: follow it.
  const onStorage = (event: StorageEvent) => {
    if (event.key !== THEME_STORAGE_KEY) return;
    const preference = isThemePreference(event.newValue) ? event.newValue : "system";
    setState({ preference, resolved: resolveTheme(preference, systemPrefersDark()) });
  };
  media?.addEventListener("change", onSystemChange);
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    media?.removeEventListener("change", onSystemChange);
    window.removeEventListener("storage", onStorage);
  };
}

/** How long the sweep runs; also used by the toggle button's icon animation. */
export const THEME_SWEEP_MS = 1100;

/**
 * Change the theme. When the resolved theme actually changes, the new one sweeps in diagonally
 * from the top-right corner (see the `theme-sweep` rules in globals.css). Without the View
 * Transitions API, or with reduced motion, the switch is instant.
 */
export function setThemePreference(preference: ThemePreference): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, preference);
  } catch {
    // not persisted; the choice still applies to this page
  }
  const previous = current();
  const next: State = { preference, resolved: resolveTheme(preference, systemPrefersDark()) };
  const update = () => flushSync(() => setState(next));

  const root = document.documentElement;
  const canAnimate =
    next.resolved !== previous.resolved &&
    typeof document.startViewTransition === "function" &&
    !prefersReducedMotion();
  if (!canAnimate) {
    update();
    return;
  }
  root.dataset.themeSweep = "";
  const transition = document.startViewTransition(update);
  void transition.finished.finally(() => {
    delete root.dataset.themeSweep;
  });
}

/** Flip between light and dark (the corner button). */
export function toggleTheme(): void {
  setThemePreference(current().resolved === "dark" ? "light" : "dark");
}

/** Test hook: forget the cached state so the next read comes from storage again. */
export function resetThemeForTests(): void {
  state = null;
}
