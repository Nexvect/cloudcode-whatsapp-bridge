import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/client";
import {
  CONFLICT_MESSAGE,
  shouldDeferRefetch,
  useOptimisticMutation,
} from "@/lib/query/optimistic";

const notifyError = vi.hoisted(() => vi.fn());
vi.mock("@/components/ui/toaster", () => ({ notifyError }));

type Item = { id: string; read: boolean };
const KEY = ["org1", "items"] as const;

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData<Item[]>(KEY, [
    { id: "a", read: false },
    { id: "b", read: false },
  ]);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

function useMarkRead(mutationFn: (id: string) => Promise<void>) {
  return useOptimisticMutation<void, string>({
    mutationKey: ["org1", "items", "mark"],
    mutationFn,
    errorTitle: "Could not mark as read",
    changes: (id) => [
      {
        queryKey: KEY,
        update: (data) =>
          (data as Item[]).map((item) => (item.id === id ? { ...item, read: true } : item)),
      },
    ],
  });
}

const deferred = () => {
  let resolve!: () => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
};

beforeEach(() => notifyError.mockReset());

describe("useOptimisticMutation", () => {
  it("changes the cache before the server answers, then refetches once it does", async () => {
    const { client, wrapper } = setup();
    const server = deferred();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useMarkRead(() => server.promise), { wrapper });

    act(() => result.current.mutate("a"));
    await waitFor(() => expect(client.getQueryData<Item[]>(KEY)?.[0]?.read).toBe(true));
    expect(shouldDeferRefetch(client, ["org1", "items", "mark"])).toBe(true);
    expect(invalidate).not.toHaveBeenCalled();

    await act(async () => server.resolve());
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: KEY });
    expect(shouldDeferRefetch(client, ["org1", "items", "mark"])).toBe(false);
    expect(notifyError).not.toHaveBeenCalled();
  });

  it("puts the old value back and shows an error toast when the server refuses", async () => {
    const { client, wrapper } = setup();
    const error = new ApiError(500, "server_error", "Boom", null);
    const { result } = renderHook(() => useMarkRead(() => Promise.reject(error)), { wrapper });

    act(() => result.current.mutate("b"));
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(client.getQueryData<Item[]>(KEY)).toEqual([
      { id: "a", read: false },
      { id: "b", read: false },
    ]);
    expect(notifyError).toHaveBeenCalledWith(error, {
      title: "Could not mark as read",
      retry: expect.any(Function),
    });
  });

  it("the error toast's Retry runs the same change again", async () => {
    const { client, wrapper } = setup();
    const error = new ApiError(503, "TEMPORARILY_UNAVAILABLE", "Busy", null);
    const send = vi.fn().mockRejectedValueOnce(error).mockResolvedValueOnce(undefined);
    const { result } = renderHook(() => useMarkRead(send), { wrapper });

    act(() => result.current.mutate("b"));
    await waitFor(() => expect(result.current.isError).toBe(true));
    const options = vi.mocked(notifyError).mock.calls[0]?.[1] as { retry: () => void };
    act(() => options.retry());
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.lastCall?.[0]).toBe("b");
    expect(client.getQueryData<Item[]>(KEY)?.find((item) => item.id === "b")?.read).toBe(true);
  });

  it("explains a 409 conflict as a change made by someone else", async () => {
    const { wrapper } = setup();
    const error = new ApiError(409, "conflict", "Version mismatch", null);
    const { result } = renderHook(() => useMarkRead(() => Promise.reject(error)), { wrapper });

    act(() => result.current.mutate("a"));
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(notifyError).toHaveBeenCalledWith(error, { title: CONFLICT_MESSAGE });
  });
});
