import { afterEach, describe, expect, it, vi } from "vitest";

import { apiFetch, ApiError } from "@/lib/api/client";

function mockFetch(status: number, body: unknown, headers: Record<string, string> = {}) {
  const fetchMock = vi
    .fn()
    .mockResolvedValue(
      new Response(body === undefined ? null : JSON.stringify(body), { status, headers }),
    );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("apiFetch", () => {
  it("returns the parsed body on success", async () => {
    mockFetch(200, { status: "ok" });
    await expect(apiFetch("/health/live")).resolves.toEqual({ status: "ok" });
  });

  it("turns the backend error shape into an ApiError", async () => {
    mockFetch(409, {
      error: {
        code: "ORGANIZATION_SLUG_TAKEN",
        message: "Taken.",
        details: {},
        request_id: "req_1",
      },
    });
    const error = await apiFetch("/api/v1/organizations").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 409,
      code: "ORGANIZATION_SLUG_TAKEN",
      requestId: "req_1",
    });
  });

  it("handles a non-JSON error (e.g. a proxy error page)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response("<html>Bad gateway</html>", { status: 502 })),
    );
    await expect(apiFetch("/x")).rejects.toMatchObject({
      status: 502,
      code: "UNEXPECTED_RESPONSE",
    });
  });

  it("sends a raw file body with its content type", async () => {
    const fetchMock = mockFetch(201, { id: "1" });
    const file = new Blob(["phone\n+923001234567\n"]);
    await apiFetch("/upload", { method: "POST", raw: file, contentType: "text/csv" });
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.body).toBe(file);
    expect(new Headers(init.headers).get("Content-Type")).toBe("text/csv");
  });

  it("sends JSON, the idempotency key and cookies", async () => {
    const fetchMock = mockFetch(201, { id: "1" });
    await apiFetch("/api/v1/organizations", {
      method: "POST",
      json: { name: "Ali" },
      idempotencyKey: "key-12345678",
    });
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.get("Idempotency-Key")).toBe("key-12345678");
    expect(init.credentials).toBe("include");
    expect(init.body).toBe(JSON.stringify({ name: "Ali" }));
  });
});
