/**
 * The form building blocks every screen already uses (TextField, SelectField, Button, FormError,
 * Notice), now drawn with the design system. Their props are unchanged, so existing screens pick
 * up the new look without edits; new code can use the pieces in `components/ui/*` directly.
 */
import { CircleAlert, CircleCheck } from "lucide-react";
import type { ComponentProps, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

import { Field } from "@/components/ui/field";
import { Input, NativeSelect, PasswordInput, Textarea } from "@/components/ui/input";
import { errorMessage } from "@/lib/api/error-message";

export { Button, type ButtonProps } from "@/components/ui/button";
export { errorMessage };
export { ErrorSummary } from "@/components/ui/error-summary";

type FieldProps = InputHTMLAttributes<HTMLInputElement> & {
  label: string;
  hint?: ReactNode;
  /** A message shown under the field, which also marks it invalid for assistive tech. */
  error?: ReactNode;
};

export function TextField({ label, hint, error, id, className, ...input }: FieldProps) {
  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {(control) =>
        input.type === "password" ? (
          <PasswordInput {...control} {...input} />
        ) : (
          <Input {...control} {...input} />
        )
      }
    </Field>
  );
}

type SelectProps = SelectHTMLAttributes<HTMLSelectElement> & {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
};

export function SelectField({
  label,
  hint,
  error,
  id,
  className,
  children,
  ...select
}: SelectProps) {
  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {(control) => (
        <NativeSelect {...control} {...select}>
          {children}
        </NativeSelect>
      )}
    </Field>
  );
}

type TextareaFieldProps = ComponentProps<typeof Textarea> & {
  label: string;
  hint?: ReactNode;
  error?: ReactNode;
};

export function TextareaField({
  label,
  hint,
  error,
  id,
  className,
  ...textarea
}: TextareaFieldProps) {
  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {(control) => <Textarea {...control} {...textarea} />}
    </Field>
  );
}

export function FormError({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p
      role="alert"
      className="border-danger-line bg-danger-subtle text-danger-fg flex items-start gap-2 rounded-lg border px-3 py-2 text-sm"
    >
      <CircleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <span>{errorMessage(error)}</span>
    </p>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return (
    <p
      role="status"
      className="border-success-line bg-success-subtle text-success-fg flex items-start gap-2 rounded-lg border px-3 py-2 text-sm"
    >
      <CircleCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <span>{children}</span>
    </p>
  );
}
