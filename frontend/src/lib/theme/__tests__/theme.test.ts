import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  getThemeSnapshot,
  resetThemeForTests,
  resolveTheme,
  setThemePreference,
  THEME_INIT_SCRIPT,
  THEME_STORAGE_KEY,
  toggleTheme,
} from "@/lib/theme/theme";

function mockMedia({ dark = false, reducedMotion = false } = {}) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => ({
      matches: query.includes("dark") ? dark : query.includes("reduce") ? reducedMotion : false,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })),
  );
}

const root = () => document.documentElement;

beforeEach(() => {
  window.localStorage.clear();
  root().className = "";
  root().removeAttribute("style");
  delete root().dataset.themeSweep;
  resetThemeForTests();
});

afterEach(() => {
  vi.unstubAllGlobals();
  // jsdom has no View Transitions; make sure no test leaks a fake one.
  delete (document as { startViewTransition?: unknown }).startViewTransition;
});

describe("resolveTheme", () => {
  it("follows the system only for the system preference", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
});

describe("THEME_INIT_SCRIPT", () => {
  it("sets the dark class before React runs, from storage or the system", () => {
    mockMedia({ dark: true });
    new Function(THEME_INIT_SCRIPT)();
    expect(root().classList.contains("dark")).toBe(true);
    expect(root().style.colorScheme).toBe("dark");

    window.localStorage.setItem(THEME_STORAGE_KEY, "light");
    new Function(THEME_INIT_SCRIPT)();
    expect(root().classList.contains("dark")).toBe(false);
  });
});

describe("setThemePreference", () => {
  it("defaults to the system theme and persists a choice", () => {
    mockMedia({ dark: true });
    expect(getThemeSnapshot()).toEqual({ preference: "system", resolved: "dark" });
    setThemePreference("light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(getThemeSnapshot()).toEqual({ preference: "light", resolved: "light" });
    expect(root().classList.contains("dark")).toBe(false);
  });

  it("switches instantly where View Transitions are not supported", () => {
    mockMedia();
    toggleTheme();
    expect(root().classList.contains("dark")).toBe(true);
    expect(root().dataset.themeSweep).toBeUndefined();
  });

  it("runs the corner sweep through a view transition when it can", async () => {
    mockMedia();
    let finish!: () => void;
    const finished = new Promise<void>((resolve) => (finish = resolve));
    const startViewTransition = vi.fn((update: () => void) => {
      expect(root().dataset.themeSweep).toBe("");
      update();
      return { finished };
    });
    Object.assign(document, { startViewTransition });

    toggleTheme();
    expect(startViewTransition).toHaveBeenCalledOnce();
    expect(root().classList.contains("dark")).toBe(true);
    finish();
    await finished;
    await Promise.resolve();
    expect(root().dataset.themeSweep).toBeUndefined();
  });

  it("skips the sweep under reduced motion", () => {
    mockMedia({ reducedMotion: true });
    const startViewTransition = vi.fn();
    Object.assign(document, { startViewTransition });
    toggleTheme();
    expect(startViewTransition).not.toHaveBeenCalled();
    expect(root().classList.contains("dark")).toBe(true);
  });
});
