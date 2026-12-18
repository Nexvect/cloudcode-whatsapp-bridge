import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { ConfirmProvider, useConfirm } from "@/components/ui/confirm";

function Harness() {
  const confirm = useConfirm();
  const [answer, setAnswer] = useState("none");
  return (
    <>
      <button
        type="button"
        onClick={async () => {
          const ok = await confirm({
            title: "Delete the rule “Welcome”?",
            description: "Its run log stays.",
            confirmLabel: "Delete rule",
            tone: "danger",
          });
          setAnswer(ok ? "yes" : "no");
        }}
      >
        Delete
      </button>
      <p>answer: {answer}</p>
    </>
  );
}

function renderHarness() {
  return render(
    <ConfirmProvider>
      <Harness />
    </ConfirmProvider>,
  );
}

describe("useConfirm", () => {
  it("names the item, starts on the safe choice and resolves true on confirm", async () => {
    renderHarness();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Delete the rule “Welcome”?")).toBeInTheDocument();
    expect(within(dialog).getByText("Its run log stays.")).toBeInTheDocument();
    await waitFor(() =>
      expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus(),
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete rule" }));
    expect(await screen.findByText("answer: yes")).toBeInTheDocument();
  });

  it("resolves false on Cancel", async () => {
    renderHarness();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("answer: no")).toBeInTheDocument();
  });

  it("throws a clear error outside the provider", () => {
    const quiet = console.error;
    console.error = () => {};
    try {
      expect(() => render(<Harness />)).toThrow(/ConfirmProvider/);
    } finally {
      console.error = quiet;
    }
  });
});
