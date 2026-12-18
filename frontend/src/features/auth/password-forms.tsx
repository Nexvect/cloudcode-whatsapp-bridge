"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Button, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading } from "@/components/ui/page";
import { forgotPassword, resetPassword } from "@/features/auth/api";
import { useHashToken } from "@/features/auth/use-hash-token";

const MIN_PASSWORD = 12;

export function ForgotPasswordForm() {
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const email = String(new FormData(event.currentTarget).get("email"));
    setBusy(true);
    setError(null);
    try {
      await forgotPassword(email);
      setSent(true);
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1 className="text-2xl font-semibold">Forgot password</h1>
      {sent ? (
        // Same message whether or not the account exists: the page must not reveal who has one.
        <Notice>If an account exists for that email, a reset link is on its way.</Notice>
      ) : (
        <form className="space-y-4" onSubmit={onSubmit}>
          <TextField label="Email" name="email" type="email" autoComplete="email" required />
          <FormError error={error} />
          <Button type="submit" busy={busy} className="w-full">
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

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password"));
    if (password !== String(form.get("confirm"))) {
      setError(new Error("mismatch"));
      return;
    }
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
  }

  if (token === null) return <Loading shape="form" rows={2} />;
  return (
    <>
      <h1 className="text-2xl font-semibold">Choose a new password</h1>
      {done ? (
        <Notice>Your password was changed and you were signed out everywhere.</Notice>
      ) : token === "" ? (
        <p role="alert" className="text-danger-fg text-sm">
          This link is incomplete. Open the link from the email again, or request a new one.
        </p>
      ) : (
        <form className="space-y-4" onSubmit={onSubmit}>
          <TextField
            label="New password"
            name="password"
            type="password"
            autoComplete="new-password"
            minLength={MIN_PASSWORD}
            hint={`At least ${MIN_PASSWORD} characters.`}
            required
          />
          <TextField
            label="Repeat new password"
            name="confirm"
            type="password"
            autoComplete="new-password"
            required
          />
          {error instanceof Error && error.message === "mismatch" ? (
            <p role="alert" className="text-danger-fg text-sm">
              The two passwords do not match.
            </p>
          ) : (
            <FormError error={error} />
          )}
          <Button type="submit" busy={busy} className="w-full">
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
