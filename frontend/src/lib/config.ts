/**
 * Public, build-time configuration.
 *
 * Only `NEXT_PUBLIC_*` variables reach the browser bundle, and everything in the bundle is
 * readable by anyone. NEVER put secrets (Meta app secret, tokens, keys) in NEXT_PUBLIC_ variables.
 */
export const config = {
  /** Empty string = same origin (production: Caddy serves the dashboard and proxies /api). */
  apiBaseUrl: (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/$/, ""),
} as const;
