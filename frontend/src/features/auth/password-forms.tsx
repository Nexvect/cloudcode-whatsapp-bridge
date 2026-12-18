"use client";

import Link from "next/link";
import { useState } from "react";

import { Button, ErrorSummary, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading } from "@/components/ui/page";
import { forgotPassword, resetPassword } from "@/features/auth/api";
import { useHashToken } from "@/features/auth/use-hash-token";
import { email, matches, minLength, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { AuthHeading } from "@/features/auth/auth-heading";

const MIN_PASSWORD = 12;

export function ForgotPasswordForm() {
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const v = useFormValidation({
    fields: {
      email: { label: "Email", rules: [required("Enter your email address."), email()] },
    },
    serverError: error,
  });

  const onSubmit = v.handleSubmit(async (form) => {
    setBusy(true);
    setError(null);
    try {
      await forgotPassword(String(form.get("email")));
      setSent(true);
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  });

  return (
    <>
      <AuthHeading title="Reset your password">
        We&apos;ll email you a link to choose a new one.
      </AuthHeading>
      {sent ? (
        // Same message whether or not the account exists: the page must not reveal who has one.
        <Notice>If an account exists for that email, a reset link is on its way.</Notice>
      ) : (
        <form className="space-y-4" {...v.formProps} onSubmit={onSubmit}>
          <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
          <TextField label="Email" type="email" autoComplete="email" {...v.field("email")} />
          <FormError error={v.otherError} />
          <Button type="submit" size="lg" busy={busy} className="w-full">
            Send reset link
          </Button>
        </form>
      )}
      <Link href="/login/" className="text-link block text-sm underline">
        Back to sign in
      </Link>
    </>
  );
}

export function ResetPasswordForm() {
  const token = useHashToken();
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const v = useFormValidation({
    fields: {
      password: {
        label: "New password",
        rules: [
          required("Choose a new password."),
          minLength(MIN_PASSWORD, `Use at least ${MIN_PASSWORD} characters.`),
        ],
      },
      confirm: {
        label: "Repeat new password",
        rules: [
          required("Type the new password again."),
          matches("password", "The two passwords don't match. Type it again."),
        ],
      },
    },
    serverError: error,
  });

  const onSubmit = v.handleSubmit(async (form) => {
    const password = String(form.get("password"));
    setBusy(true);
    setError(null);
    try {
      await resetPassword(token ?? "", password);
      setDone(true);
      window.history.replaceState(null, "", window.location.pathname); // drop the used token
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  });

  if (token === null) return <Loading shape="form" rows={2} />;
  return (
    <>
      <AuthHeading title="Choose a new password">
        Once it is saved, you are signed out on your other devices.
      </AuthHeading>
      {done ? (
        <Notice>Your password was changed and you were signed out everywhere.</Notice>
      ) : token === "" ? (
        <p role="alert" className="text-danger-fg text-sm">
          This link is incomplete. Open the link from the email again, or request a new one.
        </p>
      ) : (
        <form className="space-y-4" {...v.formProps} onSubmit={onSubmit}>
          <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
          <TextField
            label="New password"
            type="password"
            autoComplete="new-password"
            hint={`At least ${MIN_PASSWORD} characters. A short sentence is easy to remember.`}
            {...v.field("password")}
          />
          <TextField
            label="Repeat new password"
            type="password"
            autoComplete="new-password"
            {...v.field("confirm")}
          />
          <FormError error={v.otherError} />
          <Button type="submit" size="lg" busy={busy} className="w-full">
            Change password
          </Button>
        </form>
      )}
      <Link
        href={done ? "/login/" : "/forgot-password/"}
        className="text-link block text-sm underline"
      >
        {done ? "Sign in" : "Request a new link"}
      </Link>
    </>
  );
}
