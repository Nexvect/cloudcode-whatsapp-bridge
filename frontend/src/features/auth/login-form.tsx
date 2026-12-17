"use client";

/**
 * Two-step sign-in:
 *
 *   1. email + password ──► { mfa_required: false, access_token }  ──► done
 *                       └─► { mfa_required: true,  mfa_token }     ──► step 2
 *   2. 6-digit code (or recovery code) + mfa_token ──► access_token ──► done
 *
 * The `mfa_token` only proves "the password was right, 5 minutes ago". It cannot call the API.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button, FormError, TextField } from "@/components/ui/form";
import { login, verifyMfa } from "@/features/auth/api";
import { useAuth } from "@/lib/auth/auth-provider";

/** Only allow same-site paths, so `?next=https://evil.example` cannot redirect users away. */
export function safeNextPath(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

export function LoginForm() {
  const router = useRouter();
  const { completeSignIn } = useAuth();
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function finish(accessToken: string) {
    await completeSignIn(accessToken);
    const next = new URLSearchParams(window.location.search).get("next");
    router.replace(safeNextPath(next));
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  function onPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(async () => {
      const result = await login(String(form.get("email")), String(form.get("password")));
      if (result.mfa_required && result.mfa_token) setMfaToken(result.mfa_token);
      else if (result.access_token) await finish(result.access_token);
    });
  }

  function onCode(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const answer = String(new FormData(event.currentTarget).get("code")).trim();
    void run(async () => {
      const token = await verifyMfa(
        mfaToken ?? "",
        useRecoveryCode ? { recovery_code: answer } : { code: answer },
      );
      await finish(token.access_token);
    });
  }

  if (mfaToken) {
    return (
      <>
        <h1 className="text-2xl font-semibold">Two-step verification</h1>
        <form className="space-y-4" onSubmit={onCode}>
          <TextField
            key={useRecoveryCode ? "recovery" : "totp"}
            label={useRecoveryCode ? "Recovery code" : "6-digit code from your authenticator app"}
            name="code"
            required
            autoFocus
            autoComplete="one-time-code"
            inputMode={useRecoveryCode ? "text" : "numeric"}
            pattern={useRecoveryCode ? undefined : "\\d{6}"}
          />
          <FormError error={error} />
          <Button type="submit" busy={busy} className="w-full">
            Verify
          </Button>
        </form>
        <div className="flex justify-between text-sm">
          <button
            type="button"
            className="text-blue-700 underline"
            onClick={() => setUseRecoveryCode((value) => !value)}
          >
            {useRecoveryCode ? "Use authenticator code" : "Use a recovery code"}
          </button>
          <button
            type="button"
            className="text-gray-600 underline"
            onClick={() => {
              setMfaToken(null);
              setError(null);
            }}
          >
            Start over
          </button>
        </div>
      </>
    );
  }

  return (
    <>
      <h1 className="text-2xl font-semibold">Sign in</h1>
      <form className="space-y-4" onSubmit={onPassword}>
        <TextField label="Email" name="email" type="email" autoComplete="email" required />
        <TextField
          label="Password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />
        <FormError error={error} />
        <Button type="submit" busy={busy} className="w-full">
          Sign in
        </Button>
      </form>
      <Link href="/forgot-password/" className="block text-sm text-blue-700 underline">
        Forgot your password?
      </Link>
    </>
  );
}
