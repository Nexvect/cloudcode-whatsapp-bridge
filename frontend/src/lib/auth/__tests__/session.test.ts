import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { apiFetch } from "@/lib/api/client";
import {
  getAccessToken,
  onSessionEnded,
  readCsrfCookie,
  refreshAccessToken,
  setAccessToken,
} from "@/lib/auth/session";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  setAccessToken(null);
  document.cookie = "cc_csrf=csrf-123; path=/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "cc_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("refreshAccessToken", () => {
  it("sends the CSRF cookie value as a header and keeps the new token in memory", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(json(200, { access_token: "new", expires_in: 900 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(refreshAccessToken()).resolves.toBe("new");
    expect(getAccessToken()).toBe("new");
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("csrf-123");
    expect(init.credentials).toBe("include");
  });

  it("makes ONE refresh call when many requests need a token at once", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, { access_token: "t", expires_in: 900 }));
    vi.stubGlobal("fetch", fetchMock);

    const results = await Promise.all([
      refreshAccessToken(),
      refreshAccessToken(),
      refreshAccessToken(),
    ]);
    expect(results).toEqual(["t", "t", "t"]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does not call the server when no session cookie exists", async () => {
    document.cookie = "cc_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    const fetchMock = vi.fn().mockResolvedValue(json(401, { error: { code: "SESSION_INVALID" } }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(refreshAccessToken()).resolves.toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(readCsrfCookie()).toBe("");
  });
});

describe("apiFetch with an expired access token", () => {
  it("refreshes once and retries the request with the new token", async () => {
    setAccessToken("expired");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(401, { error: { code: "UNAUTHENTICATED", message: "x" } }))
      .mockResolvedValueOnce(json(200, { access_token: "fresh", expires_in: 900 }))
      .mockResolvedValueOnce(json(200, { ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/api/v1/me")).resolves.toEqual({ ok: true });
    const retried = fetchMock.mock.calls[2]?.[1] as RequestInit;
    expect(new Headers(retried.headers).get("Authorization")).toBe("Bearer fresh");
  });

  it("ends the session when the refresh also fails", async () => {
    document.cookie = "cc_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    setAccessToken("expired");
    const ended = vi.fn();
    const unsubscribe = onSessionEnded(ended);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(json(401, { error: { code: "UNAUTHENTICATED", message: "x" } })),
    );

    await expect(apiFetch("/api/v1/me")).rejects.toMatchObject({ status: 401 });
    expect(ended).toHaveBeenCalledOnce();
    expect(getAccessToken()).toBeNull();
    unsubscribe();
  });

  it("never sends a token or refreshes for anonymous calls", async () => {
    setAccessToken("secret-token");
    const fetchMock = vi
      .fn()
      .mockResolvedValue(json(401, { error: { code: "INVALID_CREDENTIALS", message: "x" } }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiFetch("/api/v1/auth/login", { anonymous: true })).rejects.toMatchObject({
      code: "INVALID_CREDENTIALS",
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(new Headers(init.headers).has("Authorization")).toBe(false);
  });
});
