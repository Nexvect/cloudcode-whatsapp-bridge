import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import AuthLayout from "@/app/(auth)/layout";

describe("AuthLayout", () => {
  it("shows the form beside a product picture that only wide screens get", () => {
    const { container } = render(
      <AuthLayout params={Promise.resolve({})}>
        <h1>Welcome back</h1>
      </AuthLayout>,
    );

    expect(screen.getByRole("main")).toContainElement(
      screen.getByRole("heading", { name: "Welcome back" }),
    );
    const showcase = container.querySelector("aside");
    expect(showcase).toHaveClass("hidden", "lg:flex");
    // The words under the picture are read out; the drawn inbox is not.
    expect(showcase).toHaveTextContent("Every WhatsApp chat, shared by your whole team.");
    expect(screen.getByText("Assigned to Sara").closest('[aria-hidden="true"]')).not.toBeNull();
  });
});
