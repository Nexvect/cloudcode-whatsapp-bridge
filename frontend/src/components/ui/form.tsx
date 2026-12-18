/**
 * The form building blocks every screen already uses (TextField, SelectField, Button, FormError,
 * Notice), now drawn with the design system. Their props are unchanged, so existing screens pick
 * up the new look without edits; new code can use the pieces in `components/ui/*` directly.
 */
import { CircleAlert, CircleCheck } from "lucide-react";
import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";

import { Field } from "@/components/ui/field";
import { Input, NativeSelect } from "@/components/ui/input";
import { errorMessage } from "@/lib/api/error-message";

export { Button, type ButtonProps } from "@/components/ui/button";
export { errorMessage };

type FieldProps = InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string };

export function TextField({ label, hint, id, className, ...input }: FieldProps) {
  return (
    <Field label={label} hint={hint} id={id} className={className}>
      {(control) => <Input {...control} {...input} />}
    </Field>
  );
}

type SelectProps = SelectHTMLAttributes<HTMLSelectElement> & { label: string };

export function SelectField({ label, id, className, children, ...select }: SelectProps) {
  return (
    <Field label={label} id={id} className={className}>
      {(control) => (
        <NativeSelect {...control} {...select}>
          {children}
        </NativeSelect>
      )}
    </Field>
  );
}

export function FormError({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p
      role="alert"
      className="flex items-start gap-2 rounded-lg border border-danger-line bg-danger-subtle px-3 py-2 text-sm text-danger-fg"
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
      className="flex items-start gap-2 rounded-lg border border-success-line bg-success-subtle px-3 py-2 text-sm text-success-fg"
    >
      <CircleCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <span>{children}</span>
    </p>
  );
}
