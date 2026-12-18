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
import { useState } from "react";

import { Button, ErrorSummary, FormError, TextField } from "@/components/ui/form";
import { login, verifyMfa } from "@/features/auth/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { email, required, sixDigitCode } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { AuthHeading } from "@/features/auth/auth-heading";
import { SignInPoints } from "@/features/auth/auth-points";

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

  const signIn = useFormValidation({
    fields: {
      email: { label: "Email", rules: [required("Enter your email address."), email()] },
      password: { label: "Password", rules: [required("Enter your password.")] },
    },
    serverError: error,
  });
  const verify = useFormValidation({
    fields: {
      code: {
        label: useRecoveryCode ? "Recovery code" : "Code",
        rules: useRecoveryCode
          ? [required("Enter one of your recovery codes.")]
          : [required("Enter the 6-digit code from your authenticator app."), sixDigitCode()],
      },
    },
    serverError: error,
  });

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

  const onPassword = signIn.handleSubmit((form) => {
    void run(async () => {
      const result = await login(String(form.get("email")), String(form.get("password")));
      if (result.mfa_required && result.mfa_token) setMfaToken(result.mfa_token);
      else if (result.access_token) await finish(result.access_token);
    });
  });

  const onCode = verify.handleSubmit((form) => {
    const answer = String(form.get("code")).replace(/\s/g, "");
    void run(async () => {
      const token = await verifyMfa(
        mfaToken ?? "",
        useRecoveryCode ? { recovery_code: answer } : { code: answer },
      );
      await finish(token.access_token);
    });
  });

  if (mfaToken) {
    return (
      <>
        <AuthHeading title="Two-step verification">
          {useRecoveryCode
            ? "Enter one of the recovery codes you saved."
            : "Open your authenticator app and enter the code it shows for CloudCode."}
        </AuthHeading>
        <form className="space-y-4" {...verify.formProps} onSubmit={onCode}>
          <ErrorSummary problems={verify.problems} focusKey={verify.focusKey} />
          <TextField
            key={useRecoveryCode ? "recovery" : "totp"}
            label={useRecoveryCode ? "Recovery code" : "6-digit code from your authenticator app"}
            {...verify.field("code")}
            autoFocus
            autoComplete="one-time-code"
            inputMode={useRecoveryCode ? "text" : "numeric"}
            hint={
              useRecoveryCode ? "One of the codes you saved when you turned this on." : undefined
            }
          />
          <FormError error={verify.otherError} />
          <Button type="submit" size="lg" busy={busy} className="w-full">
            Verify
          </Button>
        </form>
        <div className="flex justify-between text-sm">
          <button
            type="button"
            className="text-link underline"
            onClick={() => {
              setUseRecoveryCode((value) => !value);
              verify.reset();
            }}
          >
            {useRecoveryCode ? "Use authenticator code" : "Use a recovery code"}
          </button>
          <button
            type="button"
            className="text-fg-muted underline"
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
      <AuthHeading title="Welcome back">
        Sign in to pick up your team&apos;s WhatsApp conversations where you left off.
      </AuthHeading>
      <form className="space-y-4" {...signIn.formProps} onSubmit={onPassword}>
        <ErrorSummary problems={signIn.problems} focusKey={signIn.focusKey} />
        <TextField label="Email" type="email" autoComplete="email" {...signIn.field("email")} />
        <TextField
          label="Password"
          type="password"
          autoComplete="current-password"
          {...signIn.field("password")}
        />
        <FormError error={signIn.otherError} />
        <Button type="submit" size="lg" busy={busy} className="w-full">
          Sign in
        </Button>
      </form>
      <Link
        href="/forgot-password/"
        className="text-fg-muted hover:text-fg decoration-line-strong block text-center text-sm underline underline-offset-4"
      >
        Forgot your password?
      </Link>
      <SignInPoints />
    </>
  );
}
