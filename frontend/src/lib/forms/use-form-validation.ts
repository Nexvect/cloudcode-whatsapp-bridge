"use client";

/**
 * One validation behaviour for every form.
 *
 *   const v = useFormValidation({
 *     fields: { email: { label: "Email", rules: [required("Enter your email address."), email()] } },
 *     serverError: mutation.error,
 *   });
 *
 *   <form {...v.formProps} onSubmit={v.handleSubmit((data) => mutation.mutate(...))}>
 *     <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
 *     <TextField label="Email" type="email" {...v.field("email")} />
 *     <FormError error={v.otherError} />
 *
 * Timing (Baymard, Smashing Magazine "reward early, punish late"):
 *
 *   typing ──► nothing yet
 *   leave the field ──► checked, unless it is empty and the form hasn't been submitted
 *   error showing + typing ──► checked on every keystroke, cleared the moment it's fixed
 *   submit ──► everything checked; if anything is wrong, the summary at the top gets focus
 *   server says 422 ──► each field error goes next to its field, the rest into the summary
 *
 * Values are read from the form itself (by `name`), so it works for both uncontrolled forms that
 * read FormData and controlled ones. A field can pass `value` when it has no named input.
 */
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FocusEvent,
  type FormEvent,
  type FormEventHandler,
} from "react";

import { describeError, fieldLabel } from "@/lib/api/error-message";
import type { Rule } from "@/lib/forms/rules";

export type FieldSpec = {
  label: string;
  rules?: Rule[];
  /** For a field with no named input (a custom picker), its current value. */
  value?: string;
  /** Server error locations that belong to this field, besides its own name. */
  serverKeys?: string[];
  /** Check only on submit, for a choice that is valid on its own but not with the rest. */
  onSubmitOnly?: boolean;
};

/** One line of the error summary. `fieldId` makes it a link that moves focus to the field. */
export type Problem = { key: string; message: string; fieldId?: string };

type Options = {
  fields: Record<string, FieldSpec>;
  /** The latest error from the server (for example `mutation.error`), or null. */
  serverError?: unknown;
};

export function useFormValidation({ fields, serverError = null }: Options) {
  const formId = useId();
  const formRef = useRef<HTMLFormElement | null>(null);
  const [shown, setShown] = useState<Record<string, string>>({});
  const [submitted, setSubmitted] = useState(false);
  const [focusKey, setFocusKey] = useState(0);
  // Fields edited since the current server error arrived: their server message is out of date.
  const [edited, setEdited] = useState<{ for: unknown; names: string[] }>({
    for: null,
    names: [],
  });

  const fieldsRef = useRef(fields);
  useEffect(() => {
    fieldsRef.current = fields;
  });

  const idFor = useCallback((name: string) => `${formId}-${name}`, [formId]);

  const readValues = useCallback((): Record<string, string> => {
    const values: Record<string, string> = {};
    const form = formRef.current;
    for (const [name, spec] of Object.entries(fieldsRef.current)) {
      if (spec.value !== undefined) {
        values[name] = spec.value;
        continue;
      }
      const element = form?.elements.namedItem(name);
      values[name] = readElement(element);
    }
    return values;
  }, []);

  const check = useCallback((name: string, values: Record<string, string>): string | null => {
    const spec = fieldsRef.current[name];
    if (!spec) return null;
    for (const rule of spec.rules ?? []) {
      const message = rule(values[name] ?? "", { label: spec.label, values });
      if (message) return message;
    }
    return null;
  }, []);

  const recheck = useCallback(
    (name: string, flagEmpty: boolean) => {
      const values = readValues();
      const message = check(name, values);
      setShown((current) => {
        const empty = (values[name] ?? "").trim() === "";
        if (message && empty && !flagEmpty && !(name in current)) return current;
        if (!message && !(name in current)) return current;
        const next = { ...current };
        if (message) next[name] = message;
        else delete next[name];
        return next;
      });
    },
    [check, readValues],
  );

  // Worked out once per server error, so a new `fields` object each render changes nothing.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const server = useMemo(() => mapServerError(serverError, fields), [serverError]);
  const editedNames = edited.for === serverError ? edited.names : [];

  const markEdited = useCallback(
    (name: string) => {
      if (!server.fieldErrors[name]) return;
      setEdited((current) =>
        current.for === serverError
          ? current.names.includes(name)
            ? current
            : { for: serverError, names: [...current.names, name] }
          : { for: serverError, names: [name] },
      );
    },
    [server, serverError],
  );

  const nameOf = (target: EventTarget) => {
    const name = (target as HTMLInputElement).name;
    return name && name in fieldsRef.current ? name : null;
  };

  const onBlur = (event: FocusEvent<HTMLFormElement>) => {
    const name = nameOf(event.target);
    if (!name || (fieldsRef.current[name]?.onSubmitOnly && !submitted)) return;
    recheck(name, submitted);
  };

  const onChange: FormEventHandler<HTMLFormElement> = (event) => {
    const name = nameOf(event.target);
    if (!name) return;
    markEdited(name);
    if (name in shown) recheck(name, true);
  };

  /** Re-check one field now, for controlled fields without a named input. */
  const touch = useCallback(
    (name: string) => {
      markEdited(name);
      recheck(name, submitted);
    },
    [markEdited, recheck, submitted],
  );

  const handleSubmit =
    (onValid: (data: FormData, event: FormEvent<HTMLFormElement>) => void) =>
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      const values = readValues();
      const errors: Record<string, string> = {};
      for (const name of Object.keys(fieldsRef.current)) {
        const message = check(name, values);
        if (message) errors[name] = message;
      }
      setSubmitted(true);
      setShown(errors);
      if (Object.keys(errors).length > 0) {
        setFocusKey((key) => key + 1);
        return;
      }
      onValid(new FormData(event.currentTarget), event);
    };

  // A new server error with field messages moves focus to the summary, like a failed submit.
  // (Adjusting state while rendering, as React recommends over an effect for this.)
  const [seenServerError, setSeenServerError] = useState<unknown>(serverError);
  if (serverError !== seenServerError) {
    setSeenServerError(serverError);
    if (server.problems.length > 0) setFocusKey((key) => key + 1);
  }

  const errorFor = (name: string): string | undefined =>
    shown[name] ?? (editedNames.includes(name) ? undefined : server.fieldErrors[name]);

  const problems: Problem[] = [
    ...Object.keys(fields)
      .map((name) => ({ name, message: errorFor(name) }))
      .filter((entry): entry is { name: string; message: string } => Boolean(entry.message))
      // Before a submit only the server's problems are listed: inline errors stand alone.
      .filter((entry) => submitted || (server.fieldErrors[entry.name] && !shown[entry.name]))
      .map(({ name, message }) => ({ key: name, message, fieldId: idFor(name) })),
    ...server.unmatched,
  ];

  /** Clears every message. With `form: true` the inputs go back to their starting values too. */
  const reset = useCallback((options?: { form?: boolean }) => {
    if (options?.form) formRef.current?.reset();
    setShown({});
    setSubmitted(false);
    setEdited({ for: null, names: [] });
  }, []);

  return {
    formProps: { ref: formRef, noValidate: true, onBlur, onChange },
    handleSubmit,
    /** Spread into TextField / SelectField: name, id and the error to show. */
    field: (name: string) => ({ name, id: idFor(name), error: errorFor(name) }),
    error: errorFor,
    idFor,
    touch,
    problems,
    /** Changes whenever the summary should take focus. */
    focusKey,
    /** The server error when none of it could be placed on a field, for FormError. */
    otherError: server.problems.length > 0 ? null : serverError,
    reset,
  };
}

function readElement(element: Element | RadioNodeList | null | undefined): string {
  if (!element) return "";
  if (element instanceof RadioNodeList) return element.value;
  if (element instanceof HTMLInputElement && element.type === "checkbox")
    return element.checked ? element.value || "on" : "";
  if (
    element instanceof HTMLInputElement ||
    element instanceof HTMLSelectElement ||
    element instanceof HTMLTextAreaElement
  )
    return element.value;
  return "";
}

/** Splits a server error's field messages into those that belong to a field and the rest. */
export function mapServerError(error: unknown, fields: Record<string, FieldSpec>) {
  const fieldErrors: Record<string, string> = {};
  const unmatched: Problem[] = [];
  if (!error) return { fieldErrors, unmatched, problems: [] as string[] };
  const { fieldErrors: raw } = describeError(error);
  for (const [path, message] of Object.entries(raw)) {
    const name = matchField(path, fields);
    if (name) {
      if (!fieldErrors[name]) fieldErrors[name] = message;
    } else {
      const label = fieldLabel(path);
      unmatched.push({ key: `server:${path}`, message: label ? `${label}: ${message}` : message });
    }
  }
  return { fieldErrors, unmatched, problems: Object.keys(raw) };
}

function matchField(path: string, fields: Record<string, FieldSpec>): string | null {
  if (path in fields) return path;
  for (const [name, spec] of Object.entries(fields)) {
    if (spec.serverKeys?.includes(path)) return name;
  }
  const last = path.split(".").pop() ?? "";
  return last in fields ? last : null;
}
