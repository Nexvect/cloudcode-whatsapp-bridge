"use client";

import { useSyncExternalStore } from "react";

import { readTokenFromHash } from "@/features/auth/api";

const subscribe = (onChange: () => void) => {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
};

/**
 * The token from an emailed link (`/reset-password/#token=...`). `null` while pre-rendering,
 * where there is no URL yet; "" when the link has no token.
 */
export function useHashToken(): string | null {
  return useSyncExternalStore(
    subscribe,
    () => readTokenFromHash(window.location.hash),
    () => null,
  );
}
