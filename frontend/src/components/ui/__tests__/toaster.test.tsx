import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { notifyError, notifySuccess, toast, Toaster } from "@/components/ui/toaster";
import { ApiError } from "@/lib/api/client";

afterEach(() => {
  act(() => {
    toast.dismiss();
  });
});

const serverError = () => new ApiError(500, "INTERNAL_ERROR", "stack trace", "req_abc");
const notFound = () => new ApiError(404, "RULE_NOT_FOUND", "Rule not found.", "req_def");

describe("notifyError", () => {
  it("shows what failed, a plain reason, Retry and a copyable reference", async () => {
    const retry = vi.fn();
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    render(<Toaster />);

    act(() => {
      notifyError(serverError(), { title: "Couldn't save the rule", retry });
    });

    expect(await screen.findByText("Couldn't save the rule")).toBeInTheDocument();
    expect(
      screen.getByText("Something went wrong on our side. Try again in a moment."),
    ).toBeInTheDocument();
    expect(screen.queryByText("stack trace")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledTimes(1);

    act(() => {
      notifyError(serverError(), { title: "Couldn't save the rule" });
    });
    fireEvent.click(await screen.findByRole("button", { name: /Copy reference req_abc/ }));
    expect(writeText).toHaveBeenCalledWith("req_abc");
    expect(await screen.findByText("Reference copied")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("offers no Retry when trying again cannot help", async () => {
    render(<Toaster />);
    act(() => {
      notifyError(notFound(), { title: "Couldn't open the rule", retry: vi.fn() });
    });
    expect(
      await screen.findByText("Rule not found. It may have been deleted."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("collapses the same error into one toast with a count", async () => {
    render(<Toaster />);
    act(() => {
      notifyError(notFound(), "Couldn't open the rule");
      notifyError(notFound(), "Couldn't open the rule");
    });
    expect(await screen.findByText("Couldn't open the rule (2 times)")).toBeInTheDocument();
    expect(screen.queryByText("Couldn't open the rule")).not.toBeInTheDocument();
  });

  it("stays until dismissed", async () => {
    vi.useFakeTimers();
    render(<Toaster />);
    act(() => {
      notifyError(new TypeError("Failed to fetch"));
    });
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(
      screen.getByText("We couldn't reach the server. Check your connection and try again."),
    ).toBeInTheDocument();
    vi.useRealTimers();
  });
});

describe("notifySuccess", () => {
  it("offers Undo", async () => {
    const undo = vi.fn();
    render(<Toaster />);
    act(() => {
      notifySuccess("Contact archived", { undo });
    });
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(undo).toHaveBeenCalledTimes(1));
  });
});
