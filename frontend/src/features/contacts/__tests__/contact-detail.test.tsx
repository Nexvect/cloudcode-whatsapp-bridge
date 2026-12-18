import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ConfirmProvider } from "@/components/ui/confirm";
import { applyPhoneChange, type Contact } from "@/features/contacts/api";
import { ContactDetail } from "@/features/contacts/contact-detail";

const toasts = vi.hoisted(() => ({
  notifySuccess: vi.fn(),
  notifyError: vi.fn(),
}));
vi.mock("@/components/ui/toaster", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  notifySuccess: toasts.notifySuccess,
  notifyError: toasts.notifyError,
}));
vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({ organizationId: "org1", can: () => true }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const VIP = { id: "t1", name: "VIP", color: null };
const SALES = { id: "t2", name: "Sales", color: null };

const contact = (extra: Partial<Contact> = {}): Contact => ({
  id: "c1",
  display_name: "Ali Khan",
  email: null,
  status: "active",
  source: "manual",
  primary_phone: "+923001234567",
  custom_fields: {},
  identities: [],
  merged_at: null,
  merged_into_id: null,
  phones: [
    {
      id: "p1",
      e164: "+923001234567",
      is_primary: true,
      label: null,
      opt_in_status: "opted_in",
      opt_in_changed_at: null,
      suppressed_at: null,
      suppression_reason: null,
    },
    {
      id: "p2",
      e164: "+923009999999",
      is_primary: false,
      label: "Work",
      opt_in_status: "unknown",
      opt_in_changed_at: null,
      suppressed_at: null,
      suppression_reason: null,
    },
  ],
  tags: [VIP],
  created_at: "2026-12-17T00:00:00Z",
  updated_at: "2026-12-17T00:00:00Z",
  ...extra,
});

type Write = { method: string; url: string; body: unknown };

/** Serves the contact, and answers writes with `onWrite` (held until `release` when asked). */
function stub(onWrite: (write: Write) => Response, hold = false) {
  const writes: Write[] = [];
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (method !== "GET") {
        const write = { method, url, body: init?.body ? JSON.parse(String(init.body)) : null };
        writes.push(write);
        if (hold) await held;
        return onWrite(write);
      }
      if (url.endsWith("/contacts/c1")) return json(200, contact());
      if (url.endsWith("/contact-tags")) return json(200, [VIP, SALES]);
      if (url.includes("/contact-fields")) return json(200, []);
      return json(200, []);
    }),
  );
  return { writes, release };
}

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmProvider>{children}</ConfirmProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  toasts.notifySuccess.mockReset();
  toasts.notifyError.mockReset();
});
afterEach(() => vi.unstubAllGlobals());

describe("ContactDetail, instant changes", () => {
  it("unticks a tag at once, and Undo puts it back", async () => {
    const { writes, release } = stub(() => json(200, contact({ tags: [] })), true);
    wrap(<ContactDetail contactId="c1" />);

    const vip = await screen.findByRole("checkbox", { name: "VIP" });
    expect(vip).toBeChecked();
    fireEvent.click(vip);
    // Unticked before the server answers, and the box stays clickable.
    await waitFor(() => expect(vip).not.toBeChecked());
    expect(vip).toBeEnabled();
    expect(writes[0]).toMatchObject({ method: "PUT", body: { tag_ids: [] } });

    release();
    await waitFor(() => expect(toasts.notifySuccess).toHaveBeenCalled());
    const [message, options] = toasts.notifySuccess.mock.calls[0]!;
    expect(message).toBe("Removed the tag VIP");
    options.undo();
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1]).toMatchObject({ method: "PUT", body: { tag_ids: ["t1"] } });
  });

  it("puts an archive back and says why when the server refuses", async () => {
    const { release } = stub(
      () => json(500, { error: { code: "INTERNAL_ERROR", message: "boom" } }),
      true,
    );
    wrap(<ContactDetail contactId="c1" />);

    fireEvent.click(await screen.findByRole("button", { name: "Archive" }));
    // The page flips at once...
    expect(await screen.findByRole("button", { name: "Restore" })).toBeVisible();
    release();
    // ...and flips back with an error toast when the server says no.
    expect(await screen.findByRole("button", { name: "Archive" })).toBeVisible();
    expect(toasts.notifyError).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({ title: "Couldn't save the contact" }),
    );
    expect(toasts.notifySuccess).not.toHaveBeenCalled();
  });

  it("offers Undo after archiving", async () => {
    const { writes } = stub(() => json(200, contact({ status: "archived" })));
    wrap(<ContactDetail contactId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Archive" }));
    await waitFor(() => expect(toasts.notifySuccess).toHaveBeenCalled());
    const [message, options] = toasts.notifySuccess.mock.calls[0]!;
    expect(message).toBe("Contact archived");
    options.undo();
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1]).toMatchObject({ method: "PATCH", body: { status: "active" } });
  });

  it("makes another number primary at once", async () => {
    stub(() => json(200, contact()), true);
    wrap(<ContactDetail contactId="c1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Make primary" }));
    // The button moves to the old primary number straight away.
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: "Make primary" })).toHaveLength(1),
    );
    expect(screen.getAllByText("Primary")).toHaveLength(1);
  });

  it("asks before removing a number", async () => {
    const { writes } = stub(() => new Response(null, { status: 204 }));
    wrap(<ContactDetail contactId="c1" />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Remove" }))[1]!);
    expect(await screen.findByText("Remove +923009999999 from this contact?")).toBeVisible();
    expect(writes).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Remove number" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ method: "DELETE" }));
  });
});

describe("applyPhoneChange", () => {
  it("moves primary, stops bulk messages and records opt-in changes", () => {
    const now = "2026-12-18T10:00:00Z";
    const primary = applyPhoneChange(contact(), "p2", { is_primary: true }, now);
    expect(primary.phones.map((phone) => phone.is_primary)).toEqual([false, true]);
    expect(primary.primary_phone).toBe("+923009999999");

    const stopped = applyPhoneChange(contact(), "p1", { suppressed: true }, now);
    expect(stopped.phones[0]?.suppressed_at).toBe(now);
    expect(
      applyPhoneChange(stopped, "p1", { suppressed: false }, now).phones[0]?.suppressed_at,
    ).toBeNull();

    const optOut = applyPhoneChange(contact(), "p1", { opt_in_status: "opted_out" }, now);
    expect(optOut.phones[0]).toMatchObject({ opt_in_status: "opted_out", opt_in_changed_at: now });
    expect(optOut.phones[1]).toEqual(contact().phones[1]);
  });
});
