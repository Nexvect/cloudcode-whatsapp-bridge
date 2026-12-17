/**
 * Minimal typed HTTP client for the backend API.
 *
 * - Understands the backend's single error shape and turns it into an `ApiError`.
 * - Sends cookies (`credentials: "include"`) for the session-based auth arriving in Work
 *   Package 2. Auth tokens are never stored in localStorage (readable by any injected script).
 * - Never treats a request as successful unless the backend said so (spec section 20.3).
 */
import { config } from "@/lib/config";
import type { components } from "@/lib/api/schema.gen";

export type ApiErrorBody = {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
    request_id: string | null;
  };
};

export type ReadyResponse = components["schemas"]["ReadyResponse"];
export type OrganizationRead = components["schemas"]["OrganizationRead"];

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
  /** Send for create/send/run operations so a retried request is not applied twice. */
  idempotencyKey?: string;
};

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { json, idempotencyKey, headers, ...init } = options;
  const requestHeaders = new Headers(headers);
  requestHeaders.set("Accept", "application/json");
  if (json !== undefined) requestHeaders.set("Content-Type", "application/json");
  if (idempotencyKey) requestHeaders.set("Idempotency-Key", idempotencyKey);

  const response = await fetch(`${config.apiBaseUrl}${path}`, {
    ...init,
    headers: requestHeaders,
    body: json === undefined ? undefined : JSON.stringify(json),
    credentials: "include",
  });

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
