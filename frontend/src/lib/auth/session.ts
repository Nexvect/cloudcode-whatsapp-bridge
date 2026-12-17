/**
 * Where the access token lives: a module variable (memory). Never localStorage/sessionStorage:
 * any script injected into the page (XSS) could read those and send the token away.
 *
 * A page reload forgets the token on purpose. `refreshAccessToken()` then gets a new one using
 * the HttpOnly refresh cookie, which JavaScript cannot read at all.
 */
import { config } from "@/lib/config";

let accessToken: string | null = null;
let inFlightRefresh: Promise<string | null> | null = null;
const sessionEndedListeners = new Set<() => void>();

export function getAccessToken(): string | null {
  return accessToken;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

/** Called when the session can no longer be renewed (logged out elsewhere, expired, revoked). */
export function onSessionEnded(listener: () => void): () => void {
  sessionEndedListeners.add(listener);
  return () => sessionEndedListeners.delete(listener);
}

export function endSession(): void {
  accessToken = null;
  sessionEndedListeners.forEach((listener) => listener());
}

/** The CSRF cookie is deliberately readable (not HttpOnly) so we can echo it in a header. */
export function readCsrfCookie(): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie.match(/(?:^|;\s*)cc_csrf=([^;]+)/);
  return match?.[1] ? decodeURIComponent(match[1]) : "";
}

async function requestRefresh(): Promise<Response> {
  return fetch(`${config.apiBaseUrl}/api/v1/auth/refresh`, {
    method: "POST",
    credentials: "include", // send the HttpOnly refresh cookie
    headers: { Accept: "application/json", "X-CSRF-Token": readCsrfCookie() },
  });
}

async function doRefresh(): Promise<string | null> {
  // The CSRF cookie is set and cleared together with the refresh cookie. No CSRF cookie means
  // no session, so skip a request that could only fail (visitors on the login page).
  if (readCsrfCookie() === "") {
    accessToken = null;
    return null;
  }
  let response = await requestRefresh();
  if (response.status === 401) {
    // Another tab may have rotated the refresh cookie a
    // moment ago; the browser now holds the new one, so a single retry succeeds in that case.
    await new Promise((resolve) => setTimeout(resolve, 300));
    response = await requestRefresh();
  }
  if (!response.ok) {
    accessToken = null;
    return null;
  }
  const body = (await response.json()) as { access_token: string };
  accessToken = body.access_token;
  return accessToken;
}

/**
 * Get a fresh access token. Many requests can fail with 401 at the same moment; they all share
 * ONE refresh call ("single flight"), because each refresh rotates the cookie and parallel
 * refreshes would look like token theft to the server.
 */
export function refreshAccessToken(): Promise<string | null> {
  inFlightRefresh ??= doRefresh().finally(() => {
    inFlightRefresh = null;
  });
  return inFlightRefresh;
}
