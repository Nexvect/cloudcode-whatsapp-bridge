import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { TextField } from "@/components/ui/form";

it("lets people show and hide a password without losing it", () => {
  render(<TextField label="Password" name="password" type="password" defaultValue="s3cret pass" />);
  const field = screen.getByLabelText("Password");
  const toggle = screen.getByRole("button", { name: "Show password" });
  expect(field).toHaveAttribute("type", "password");
  expect(toggle).toHaveAttribute("aria-pressed", "false");

  fireEvent.click(toggle);
  expect(field).toHaveAttribute("type", "text");
  expect(field).toHaveValue("s3cret pass");
  expect(toggle).toHaveAttribute("aria-pressed", "true");

  fireEvent.click(toggle);
  expect(field).toHaveAttribute("type", "password");
});
