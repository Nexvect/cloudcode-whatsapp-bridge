import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import AuthLayout from "@/app/(auth)/layout";
import { JoinPoints, SignInPoints } from "@/features/auth/auth-points";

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

  it("lists what keeps an account safe under sign-in, and what joining gets you", () => {
    const { unmount } = render(<SignInPoints />);
    const safety = screen.getByRole("region", { name: "Built for teams" });
    expect(safety).toHaveTextContent("Two-step sign-in");
    expect(safety).toHaveTextContent("Roles and permissions");
    expect(safety).toHaveTextContent("Audit log");
    unmount();

    render(<JoinPoints />);
    expect(
      screen.getByRole("region", { name: "What you can do once you're in" }),
    ).toHaveTextContent("Leave notes for your team");
  });
});
