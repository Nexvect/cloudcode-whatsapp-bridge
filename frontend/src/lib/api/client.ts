/**
 * Minimal typed HTTP client for the backend API.
 *
 * - Understands the backend's single error shape and turns it into an `ApiError`.
 * - Adds the in-memory access token. On a 401 it refreshes the session ONCE and retries; if
 *   that fails, the session has ended (`endSession`) and the app shows the login page.
 * - Never treats a request as successful unless the backend said so (spec section 20.3).
 */
import { config } from "@/lib/config";
import type { components } from "@/lib/api/schema.gen";
import { endSession, getAccessToken, refreshAccessToken } from "@/lib/auth/session";

export type ApiErrorBody = {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
    request_id: string | null;
  };
};

export type Schemas = components["schemas"];
export type ReadyResponse = Schemas["ReadyResponse"];
export type OrganizationRead = Schemas["OrganizationRead"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== "object" || value === null || !("error" in value)) return false;
  const error = (value as { error: unknown }).error;
  return typeof error === "object" && error !== null && "code" in error && "message" in error;
}

type RequestOptions = Omit<RequestInit, "body"> & {
  json?: unknown;
  /** A raw body (for example a CSV file) sent as is with `contentType`. Not used with `json`. */
  raw?: Blob;
  contentType?: string;
  /** Send for create/send/run operations so a retried request is not applied twice. */
  idempotencyKey?: string;
  /** Public endpoints (login, password reset): no token, no refresh-and-retry. */
  anonymous?: boolean;
};

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { json, raw, contentType, idempotencyKey, headers, anonymous = false, ...init } = options;

  const send = (token: string | null) => {
    const requestHeaders = new Headers(headers);
    requestHeaders.set("Accept", "application/json");
    if (json !== undefined) requestHeaders.set("Content-Type", "application/json");
    if (raw !== undefined) {
      requestHeaders.set("Content-Type", contentType ?? (raw.type || "application/octet-stream"));
    }
    if (idempotencyKey) requestHeaders.set("Idempotency-Key", idempotencyKey);
    if (token && !anonymous) requestHeaders.set("Authorization", `Bearer ${token}`);
    return fetch(`${config.apiBaseUrl}${path}`, {
      ...init,
      headers: requestHeaders,
      body: raw ?? (json === undefined ? undefined : JSON.stringify(json)),
      credentials: "include",
    });
  };

  let response = await send(getAccessToken());
  if (response.status === 401 && !anonymous) {
    // Access tokens live 15 minutes: an expired one is normal. Renew once, then retry.
    const fresh = await refreshAccessToken();
    if (fresh === null) {
      endSession();
    } else {
      response = await send(fresh);
    }
  }

  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    if (isApiErrorBody(body)) {
      const { code, message, request_id, details } = body.error;
      throw new ApiError(response.status, code, message, request_id, details);
    }
    throw new ApiError(
      response.status,
      "UNEXPECTED_RESPONSE",
      "The server returned an unexpected response.",
      response.headers.get("X-Request-ID"),
    );
  }
  return body as T;
}

/**
 * Download a file (for example a CSV export) with the user's session, and hand it to the
 * browser as a download. A plain link would not carry the access token.
 */
export async function apiDownload(path: string, filename: string): Promise<void> {
  const send = (token: string | null) =>
    fetch(`${config.apiBaseUrl}${path}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      credentials: "include",
    });
  let response = await send(getAccessToken());
  if (response.status === 401) {
    const fresh = await refreshAccessToken();
    if (fresh === null) endSession();
    else response = await send(fresh);
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    if (isApiErrorBody(body)) {
      const { code, message, request_id, details } = body.error;
      throw new ApiError(response.status, code, message, request_id, details);
    }
    throw new ApiError(
      response.status,
      "UNEXPECTED_RESPONSE",
      "The server returned an unexpected response.",
      response.headers.get("X-Request-ID"),
    );
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
