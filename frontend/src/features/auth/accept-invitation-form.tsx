"use client";

/**
 * Invitation link: `/accept-invitation/#token=...`.
 *
 * A person who has no account yet must choose a name and password. A person who already has
 * an account (invited to a second organization) only confirms: the backend answers
 * PASSWORD_REQUIRED when a new account needs a password, and we then show those fields.
 */
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Button, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading } from "@/components/ui/page";
import { acceptInvitation } from "@/features/auth/api";
import { useHashToken } from "@/features/auth/use-hash-token";
import { ApiError } from "@/lib/api/client";

export function AcceptInvitationForm() {
  const token = useHashToken();
  const [needsAccount, setNeedsAccount] = useState(false);
  const [acceptedEmail, setAcceptedEmail] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      const result = await acceptInvitation({
        token: token ?? "",
        full_name: needsAccount ? String(form.get("full_name")) : null,
        password: needsAccount ? String(form.get("password")) : null,
      });
      setAcceptedEmail(result.email);
      window.history.replaceState(null, "", window.location.pathname);
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "PASSWORD_REQUIRED") {
        setNeedsAccount(true);
      } else {
        setError(caught);
      }
    } finally {
      setBusy(false);
    }
  }

  if (token === null) return <Loading shape="form" rows={2} />;
  if (acceptedEmail) {
    return (
      <>
        <h1 className="text-2xl font-semibold">You are in</h1>
        <Notice>Invitation accepted. Sign in as {acceptedEmail} to continue.</Notice>
        <Link href="/login/" className="text-link block text-sm underline">
          Sign in
        </Link>
      </>
    );
  }
  if (token === "") {
    return (
      <p role="alert" className="text-danger-fg text-sm">
        This invitation link is incomplete. Open the link from the email again.
      </p>
    );
  }
  return (
    <>
      <h1 className="text-2xl font-semibold">Accept invitation</h1>
      <form className="space-y-4" onSubmit={onSubmit}>
        {needsAccount ? (
          <>
            <p className="text-fg-muted text-sm">Create your account to join.</p>
            <TextField label="Your name" name="full_name" autoComplete="name" required />
            <TextField
              label="Choose a password"
              name="password"
              type="password"
              autoComplete="new-password"
              minLength={12}
              hint="At least 12 characters."
              required
            />
          </>
        ) : (
          <p className="text-fg-muted text-sm">You were invited to join an organization.</p>
        )}
        <FormError error={error} />
        <Button type="submit" busy={busy} className="w-full">
          {needsAccount ? "Create account and join" : "Accept invitation"}
        </Button>
      </form>
    </>
  );
}
