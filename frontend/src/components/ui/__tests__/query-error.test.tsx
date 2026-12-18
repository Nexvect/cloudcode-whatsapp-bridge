import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { QueryError } from "@/components/ui/query-error";

it("says what failed and refetches on Retry", () => {
  const refetch = vi.fn();
  render(<QueryError query={{ error: new Error("Network down"), refetch }} what="contacts" />);
  expect(screen.getByRole("alert")).toHaveTextContent("Could not load contacts.");
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(refetch).toHaveBeenCalledOnce();
});
