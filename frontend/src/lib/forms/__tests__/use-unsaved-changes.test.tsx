import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmProvider } from "@/components/ui/confirm";
import { internalHref, LEAVE_TITLE, useUnsavedChanges } from "@/lib/forms/use-unsaved-changes";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

afterEach(() => push.mockReset());

function Page() {
  const [text, setText] = useState("");
  useUnsavedChanges(text !== "");
  return (
    <div>
      <input aria-label="Note" value={text} onChange={(event) => setText(event.target.value)} />
      {/* Stops jsdom from trying to load the page; our guard runs first, in the capture phase. */}
      <a href="/contacts/" onClick={(event) => event.preventDefault()}>
        Contacts
      </a>
    </div>
  );
}

const click = (link: HTMLElement) =>
  fireEvent.click(link, { button: 0, bubbles: true, cancelable: true });

describe("useUnsavedChanges", () => {
  it("lets people leave freely when nothing changed", () => {
    render(
      <ConfirmProvider>
        <Page />
      </ConfirmProvider>,
    );
    click(screen.getByRole("link", { name: "Contacts" }));
    expect(screen.queryByText(LEAVE_TITLE)).toBeNull();
  });

  it("asks before leaving with unsaved changes, and stays on Keep editing", async () => {
    render(
      <ConfirmProvider>
        <Page />
      </ConfirmProvider>,
    );
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "half done" } });
    click(screen.getByRole("link", { name: "Contacts" }));
    expect(await screen.findByText(LEAVE_TITLE)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
    await vi.waitFor(() => expect(screen.queryByText(LEAVE_TITLE)).toBeNull());
    expect(push).not.toHaveBeenCalled();
  });

  it("goes on to the link when they choose to leave", async () => {
    render(
      <ConfirmProvider>
        <Page />
      </ConfirmProvider>,
    );
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "half done" } });
    click(screen.getByRole("link", { name: "Contacts" }));
    fireEvent.click(await screen.findByRole("button", { name: "Leave without saving" }));
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith("/contacts/"));
  });

  it("asks the browser to warn on reload or close while dirty", () => {
    render(
      <ConfirmProvider>
        <Page />
      </ConfirmProvider>,
    );
    const before = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(before);
    expect(before.defaultPrevented).toBe(false);
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "x" } });
    const after = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(after);
    expect(after.defaultPrevented).toBe(true);
  });
});

describe("internalHref", () => {
  const clickOn = (html: string, init: MouseEventInit = {}) => {
    document.body.innerHTML = html;
    const anchor = document.querySelector("a")!;
    const event = new MouseEvent("click", { button: 0, bubbles: true, ...init });
    Object.defineProperty(event, "target", { value: anchor });
    return internalHref(event);
  };

  it("returns the path for an in-app link", () => {
    expect(clickOn('<a href="/settings/?tab=users">x</a>')).toBe("/settings/?tab=users");
  });

  it("ignores links that don't leave this page or open elsewhere", () => {
    expect(clickOn('<a href="https://example.org/">x</a>')).toBeNull();
    expect(clickOn('<a href="/x/" target="_blank">x</a>')).toBeNull();
    expect(clickOn('<a href="/x/" download>x</a>')).toBeNull();
    expect(clickOn('<a href="/x/">x</a>', { metaKey: true })).toBeNull();
    expect(clickOn(`<a href="${window.location.pathname}#field">x</a>`)).toBeNull();
  });
});
