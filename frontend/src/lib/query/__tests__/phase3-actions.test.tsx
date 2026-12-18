import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  contactKeys,
  contactQuery,
  useArchiveField,
  type CustomField,
} from "@/features/contacts/api";
import { keys as settingsKeys, useRenameTeam, type Team } from "@/features/settings/api";
import { PREFETCH_FRESH_MS, usePrefetch } from "@/lib/query/prefetch";

const notifyError = vi.hoisted(() => vi.fn());
vi.mock("@/components/ui/toaster", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  notifyError,
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const refuse = () => json(500, { error: { code: "INTERNAL_ERROR", message: "boom" } });

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

/** Holds every write until `release`, answering with `answer`. */
function holdWrites(answer: () => Response) {
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method && init.method !== "GET") {
      await held;
      return answer();
    }
    return new Promise<Response>(() => undefined); // refetches never land
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, release };
}

beforeEach(() => notifyError.mockReset());
afterEach(() => vi.unstubAllGlobals());

const team = (id: string, name: string): Team =>
  ({ id, name, description: null, is_default: false, status: "active" }) as Team;

describe("useRenameTeam", () => {
  it("shows the new name at once and puts the old one back if the server refuses", async () => {
    const { client, wrapper } = setup();
    client.setQueryData(settingsKeys.teams("org1"), [team("a", "Sales"), team("b", "Support")]);
    const { release } = holdWrites(refuse);
    const { result } = renderHook(() => useRenameTeam("org1"), { wrapper });

    act(() => result.current.mutate({ teamId: "a", name: "Sales EU" }));
    await waitFor(() =>
      expect(client.getQueryData<Team[]>(settingsKeys.teams("org1"))?.[0]?.name).toBe("Sales EU"),
    );
    release();
    await waitFor(() => expect(notifyError).toHaveBeenCalled());
    expect(client.getQueryData<Team[]>(settingsKeys.teams("org1"))?.[0]?.name).toBe("Sales");
    expect(notifyError.mock.calls[0]?.[1]).toMatchObject({ title: "Couldn't rename the team" });
  });
});

describe("useArchiveField", () => {
  const field: CustomField = {
    id: "f1",
    key: "city",
    label: "City",
    field_type: "text",
    archived_at: null,
  };

  it("archives at once and rolls back with a toast on failure", async () => {
    const { client, wrapper } = setup();
    client.setQueryData(contactKeys.fields("org1"), [field]);
    const { release } = holdWrites(refuse);
    const { result } = renderHook(() => useArchiveField("org1"), { wrapper });

    act(() => result.current.mutate({ fieldId: "f1", archived: true }));
    await waitFor(() =>
      expect(
        client.getQueryData<CustomField[]>(contactKeys.fields("org1"))?.[0]?.archived_at,
      ).not.toBeNull(),
    );
    release();
    await waitFor(() => expect(notifyError).toHaveBeenCalled());
    expect(
      client.getQueryData<CustomField[]>(contactKeys.fields("org1"))?.[0]?.archived_at,
    ).toBeNull();
  });
});

describe("usePrefetch", () => {
  function Links() {
    const prefetch = usePrefetch();
    return (
      <a href="/contacts/view/?id=c1" {...prefetch(contactQuery("org1", "c1"))}>
        Ali Khan
      </a>
    );
  }

  it("loads a contact when pointed at or focused, and only once while it's fresh", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetchMock = vi.fn(async () => json(200, { id: "c1", display_name: "Ali Khan" }));
    vi.stubGlobal("fetch", fetchMock);
    const { client, wrapper: Wrapper } = setup();
    render(
      <Wrapper>
        <Links />
      </Wrapper>,
    );
    const link = screen.getByRole("link", { name: "Ali Khan" });

    fireEvent.mouseEnter(link);
    await waitFor(() => expect(client.getQueryData(contactKeys.one("org1", "c1"))).toBeTruthy());
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.focus(link);
    fireEvent.mouseEnter(link);
    await Promise.resolve();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(PREFETCH_FRESH_MS + 1);
    fireEvent.focus(link);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    vi.useRealTimers();
  });
});
