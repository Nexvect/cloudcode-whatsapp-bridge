/** Calls for the public auth pages and the signed-in user's own security settings. */
import { apiFetch, type Schemas } from "@/lib/api/client";
import { readCsrfCookie } from "@/lib/auth/session";

export type LoginResult = Schemas["LoginResult"];
export type AccessToken = Schemas["AccessTokenResponse"];

export const login = (email: string, password: string) =>
  apiFetch<LoginResult>("/api/v1/auth/login", {
    method: "POST",
    json: { email, password },
    anonymous: true,
  });

/** Second login step. Send either a 6-digit authenticator code or a recovery code. */
export const verifyMfa = (mfaToken: string, answer: { code?: string; recovery_code?: string }) =>
  apiFetch<AccessToken>("/api/v1/auth/mfa/verify", {
    method: "POST",
    json: { mfa_token: mfaToken, ...answer },
    anonymous: true,
  });

export const logout = () =>
  apiFetch<void>("/api/v1/auth/logout", {
    method: "POST",
    headers: { "X-CSRF-Token": readCsrfCookie() },
    anonymous: true,
  });

export const forgotPassword = (email: string) =>
  apiFetch<void>("/api/v1/auth/forgot-password", {
    method: "POST",
    json: { email },
    anonymous: true,
  });

export const resetPassword = (token: string, newPassword: string) =>
  apiFetch<void>("/api/v1/auth/reset-password", {
    method: "POST",
    json: { token, new_password: newPassword },
    anonymous: true,
  });

export const acceptInvitation = (body: Schemas["AcceptInvitationRequest"]) =>
  apiFetch<Schemas["AcceptInvitationResult"]>("/api/v1/auth/accept-invitation", {
    method: "POST",
    json: body,
    anonymous: true,
  });

export const startMfaSetup = () =>
  apiFetch<Schemas["MfaSetupResponse"]>("/api/v1/auth/mfa/setup", { method: "POST" });

export const confirmMfaSetup = (code: string) =>
  apiFetch<Schemas["RecoveryCodesResponse"]>("/api/v1/auth/mfa/setup/confirm", {
    method: "POST",
    json: { code },
  });

export const disableMfa = (password: string, code: string) =>
  apiFetch<void>("/api/v1/auth/mfa/disable", { method: "POST", json: { password, code } });

/**
 * Tokens in emailed links travel in the URL *fragment* (`#token=...`). Browsers never send the
 * fragment to any server, so it does not end up in proxy logs or `Referer` headers.
 */
export function readTokenFromHash(hash: string): string {
  return new URLSearchParams(hash.replace(/^#/, "")).get("token") ?? "";
}
