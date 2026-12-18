"use client";

/**
 * Invitation link: `/accept-invitation/#token=...`.
 *
 * A person who has no account yet must choose a name and password. A person who already has
 * an account (invited to a second organization) only confirms: the backend answers
 * PASSWORD_REQUIRED when a new account needs a password, and we then show those fields.
 */
import Link from "next/link";
import { useState } from "react";

import { Button, ErrorSummary, FormError, Notice, TextField } from "@/components/ui/form";
import { Loading } from "@/components/ui/page";
import { acceptInvitation } from "@/features/auth/api";
import { useHashToken } from "@/features/auth/use-hash-token";
import { ApiError } from "@/lib/api/client";
import { minLength, required } from "@/lib/forms/rules";
import { useFormValidation } from "@/lib/forms/use-form-validation";
import { AuthHeading } from "@/features/auth/auth-heading";
import { JoinPoints } from "@/features/auth/auth-points";

export function AcceptInvitationForm() {
  const token = useHashToken();
  const [needsAccount, setNeedsAccount] = useState(false);
  const [acceptedEmail, setAcceptedEmail] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const v = useFormValidation({
    fields: needsAccount
      ? {
          full_name: { label: "Your name", rules: [required("Enter your name.")] },
          password: {
            label: "Choose a password",
            rules: [required("Choose a password."), minLength(12, "Use at least 12 characters.")],
          },
        }
      : {},
    serverError: error,
  });

  const onSubmit = v.handleSubmit(async (form) => {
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
  });

  if (token === null) return <Loading shape="form" rows={2} />;
  if (acceptedEmail) {
    return (
      <>
        <AuthHeading title="You're in" />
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
      <AuthHeading title="Join your team">
        {needsAccount
          ? "Set up your account to start answering your team's WhatsApp chats."
          : "You've been invited to an organization on CloudCode."}
      </AuthHeading>
      <form className="space-y-4" {...v.formProps} onSubmit={onSubmit}>
        <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
        {needsAccount ? (
          <>
            <TextField label="Your name" autoComplete="name" {...v.field("full_name")} />
            <TextField
              label="Choose a password"
              type="password"
              autoComplete="new-password"
              hint="At least 12 characters. A short sentence is easy to remember."
              {...v.field("password")}
            />
          </>
        ) : null}
        <FormError error={v.otherError} />
        <Button type="submit" size="lg" busy={busy} className="w-full">
          {needsAccount ? "Create account and join" : "Accept invitation"}
        </Button>
      </form>
      <JoinPoints />
    </>
  );
}
