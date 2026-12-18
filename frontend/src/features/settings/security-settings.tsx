"use client";

/**
 * Two-step verification (TOTP) for the signed-in user.
 *
 *   off ──"Turn on"──► POST /mfa/setup ──► secret shown ──► user types a code
 *        ──► POST /mfa/setup/confirm ──► 10 recovery codes shown ONCE ──► on
 *
 * The secret is not saved as "enabled" until a correct code proves the app was set up.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button, ErrorSummary, FormError, Notice, TextField } from "@/components/ui/form";
import { PageHeader } from "@/components/ui/page";
import { confirmMfaSetup, disableMfa, startMfaSetup } from "@/features/auth/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { required, sixDigitCode } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import type { Schemas } from "@/lib/api/client";

export function SecuritySettings() {
  const { me } = useAuth();
  const queryClient = useQueryClient();
  const [setup, setSetup] = useState<Schemas["MfaSetupResponse"] | null>(null);
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  const confirmForm = useFormValidation({
    fields: {
      code: {
        label: "6-digit code",
        rules: [required("Enter the 6-digit code your app shows."), sixDigitCode()],
      },
    },
    serverError: error,
  });
  const disableForm = useFormValidation({
    fields: {
      password: { label: "Password", rules: [required("Enter your password.")] },
      code: {
        label: "Current 6-digit code",
        rules: [required("Enter the 6-digit code your app shows now."), sixDigitCode()],
      },
    },
    serverError: error,
  });

  const reloadMe = () => queryClient.invalidateQueries({ queryKey: ["me"] });

  const onConfirm = confirmForm.handleSubmit((form) => {
    const code = String(form.get("code")).replace(/\s/g, "");
    void run(async () => {
      const result = await confirmMfaSetup(code);
      setSetup(null);
      setRecoveryCodes(result.recovery_codes);
      await reloadMe();
    });
  });

  const onDisable = disableForm.handleSubmit((form) => {
    void run(async () => {
      await disableMfa(String(form.get("password")), String(form.get("code")).replace(/\s/g, ""));
      setNotice("Two-step verification is off.");
      await reloadMe();
    });
  });

  const enabled = me?.user.mfa_enabled ?? false;
  return (
    <div className="max-w-xl space-y-4">
      <PageHeader title="My security" />
      <h2 className="text-lg font-medium">Two-step verification</h2>
      {notice ? <Notice>{notice}</Notice> : null}

      {recoveryCodes ? (
        <div className="border-warning-line bg-warning-subtle space-y-2 rounded border p-4">
          <p className="font-medium">Save these recovery codes now. They are shown only once.</p>
          <p className="text-sm">
            Each code works one time, if you lose your phone. Store them in a password manager.
          </p>
          <ul className="grid grid-cols-2 gap-1 font-mono text-sm">
            {recoveryCodes.map((code) => (
              <li key={code}>{code}</li>
            ))}
          </ul>
          <Button variant="secondary" onClick={() => setRecoveryCodes(null)}>
            I saved them
          </Button>
        </div>
      ) : enabled ? (
        <form
          {...disableForm.formProps}
          className="space-y-3"
          onSubmit={onDisable}
          aria-label="Turn off two-step verification"
        >
          <p className="text-success-fg text-sm">On. Sign-in asks for a code from your app.</p>
          <ErrorSummary problems={disableForm.problems} focusKey={disableForm.focusKey} />
          <TextField
            label="Password"
            type="password"
            autoComplete="current-password"
            {...disableForm.field("password")}
          />
          <TextField
            label="Current 6-digit code"
            inputMode="numeric"
            autoComplete="one-time-code"
            {...disableForm.field("code")}
          />
          <FormError error={disableForm.otherError} />
          <Button type="submit" variant="danger" busy={busy}>
            Turn off
          </Button>
        </form>
      ) : setup ? (
        <form
          {...confirmForm.formProps}
          className="space-y-3"
          onSubmit={onConfirm}
          aria-label="Confirm two-step verification"
        >
          <ErrorSummary problems={confirmForm.problems} focusKey={confirmForm.focusKey} />
          <p className="text-sm">
            In your authenticator app (Google Authenticator, 1Password, Authy…), add an account with
            this key, then enter the 6-digit code it shows.
          </p>
          <p className="bg-muted rounded p-2 font-mono text-sm break-all" aria-label="Setup key">
            {setup.secret}
          </p>
          <details className="text-fg-muted text-xs">
            <summary>Setup link (for apps that accept otpauth:// links)</summary>
            <p className="break-all">{setup.otpauth_uri}</p>
          </details>
          <TextField
            label="6-digit code"
            inputMode="numeric"
            autoComplete="one-time-code"
            {...confirmForm.field("code")}
          />
          <FormError error={confirmForm.otherError} />
          <Button type="submit" busy={busy}>
            Confirm and turn on
          </Button>
        </form>
      ) : (
        <>
          <p className="text-fg-muted text-sm">
            Off. With two-step verification, a stolen password alone is not enough to sign in.
          </p>
          <FormError error={error} />
          <Button busy={busy} onClick={() => void run(async () => setSetup(await startMfaSetup()))}>
            Turn on
          </Button>
        </>
      )}
    </div>
  );
}
