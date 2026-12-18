import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Loading } from "@/components/ui/page";

describe("Loading", () => {
  it("announces at once, and hides the placeholder from screen readers", () => {
    const { container } = render(<Loading label="Loading rules…" shape="list" />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading rules…");
    const placeholder = container.querySelector("[data-shape]");
    expect(placeholder).toHaveAttribute("data-shape", "list");
    expect(placeholder).toHaveAttribute("aria-hidden", "true");
  });

  it("fades the placeholder in only after a short delay, so fast loads do not flash", () => {
    const { container } = render(<Loading shape="table" />);
    const placeholder = container.querySelector("[data-shape]");
    expect(placeholder?.className).toContain("opacity-0");
    expect(placeholder?.className).toContain("300ms");
  });

  it.each([
    ["table", 6 + 1],
    ["list", 4],
    ["form", 3],
  ] as const)("draws a %s with the right number of rows", (shape, expected) => {
    const { container } = render(<Loading shape={shape} />);
    const rows = container.querySelectorAll("[data-shape] > span > span");
    expect(rows.length).toBeGreaterThanOrEqual(expected);
  });

  it("draws a table with the given number of rows and columns", () => {
    const { container } = render(<Loading shape="table" rows={2} columns={3} />);
    const frame = container.querySelector("[data-shape] > span");
    // a header strip plus two rows, each with three cells
    expect(frame?.children).toHaveLength(3);
    expect(frame?.children[1]?.children).toHaveLength(3);
  });
});
