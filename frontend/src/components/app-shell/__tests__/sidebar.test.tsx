import { act, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ShellProvider, SIDEBAR_STORAGE_KEY } from "@/components/app-shell/shell-context";
import { Sidebar } from "@/components/app-shell/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    me: { platform_roles: [], platform_permissions: [], memberships: [] },
    membership: { organization_name: "Acme", permissions: [] },
  }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

function renderSidebar() {
  return render(
    <TooltipProvider>
      <ShellProvider>
        <Sidebar />
        <textarea aria-label="Reply" />
      </ShellProvider>
    </TooltipProvider>,
  );
}

const desktopNav = () => screen.getAllByRole("navigation", { name: "Main" })[0]!;
const toggle = () => screen.getByRole("button", { name: /(Collapse|Expand) sidebar/ });

beforeEach(() => window.localStorage.clear());

describe("Sidebar", () => {
  it("collapses to an icon rail and back, and remembers it", () => {
    renderSidebar();
    expect(desktopNav()).toHaveClass("w-60");
    expect(toggle()).toHaveAttribute("aria-expanded", "true");

    fireEvent.click(toggle());
    expect(desktopNav()).toHaveClass("w-14");
    expect(toggle()).toHaveAccessibleName("Expand sidebar");
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
    expect(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe("collapsed");

    fireEvent.click(toggle());
    expect(desktopNav()).toHaveClass("w-60");
    expect(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe("expanded");
  });

  it("keeps every link named by its label while collapsed", () => {
    window.localStorage.setItem(SIDEBAR_STORAGE_KEY, "collapsed");
    renderSidebar();
    expect(desktopNav()).toHaveClass("w-14");
    const home = screen.getAllByRole("link", { name: "Dashboard" })[0]!;
    expect(home).toBeInTheDocument();
    expect(home.querySelector("span")).toHaveClass("opacity-0", "max-w-0");
  });

  it("toggles with ⌘B or Ctrl+B, but not while typing", () => {
    renderSidebar();
    act(() => {
      fireEvent.keyDown(window, { key: "b", metaKey: true });
    });
    expect(desktopNav()).toHaveClass("w-14");
    act(() => {
      fireEvent.keyDown(window, { key: "b", ctrlKey: true });
    });
    expect(desktopNav()).toHaveClass("w-60");

    const reply = screen.getByRole("textbox", { name: "Reply" });
    act(() => {
      fireEvent.keyDown(reply, { key: "b", ctrlKey: true });
    });
    expect(desktopNav()).toHaveClass("w-60");
  });

  it("follows a change made in another tab", () => {
    renderSidebar();
    act(() => {
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, "collapsed");
      window.dispatchEvent(new StorageEvent("storage", { key: SIDEBAR_STORAGE_KEY }));
    });
    expect(desktopNav()).toHaveClass("w-14");
  });

  it("has no serious accessibility problems, open or collapsed", async () => {
    const { container } = renderSidebar();
    for (const state of ["expanded", "collapsed"]) {
      const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
      const serious = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical",
      );
      expect(serious, state).toEqual([]);
      fireEvent.click(toggle());
    }
  });
});
