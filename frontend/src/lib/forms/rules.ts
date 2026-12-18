/**
 * Small, plain-language checks for form fields. Each rule gets the field's value as text and
 * returns a message to show, or null when the value is fine.
 *
 *   const rules = { email: [required("Enter your email address."), email()] };
 *
 * Every rule except `required` ignores empty values, so an optional field is only checked once
 * something is typed in it. The messages say what to do, not what went wrong.
 */
export type RuleContext = {
  /** The field's label, for default messages. */
  label: string;
  /** Every field's current value, for rules that compare fields. */
  values: Record<string, string>;
};

export type Rule = (value: string, context: RuleContext) => string | null;

const isEmpty = (value: string) => value.trim() === "";

export function required(message?: string): Rule {
  return (value, { label }) => (isEmpty(value) ? (message ?? `Fill in ${lower(label)}.`) : null);
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function email(message = "Enter an email address like name@example.com."): Rule {
  return (value) => (isEmpty(value) || EMAIL.test(value.trim()) ? null : message);
}

/** Spaces, dashes, dots and brackets people type in phone numbers, which we ignore. */
export function phoneDigits(value: string): string {
  return value.replace(/[\s\-().]/g, "");
}

export function phone(
  message = "Enter the number with its country code, like +44 7700 900123.",
): Rule {
  return (value) =>
    isEmpty(value) || /^\+?[1-9]\d{6,14}$/.test(phoneDigits(value)) ? null : message;
}

export function minLength(length: number, message?: string): Rule {
  return (value, { label }) =>
    isEmpty(value) || value.length >= length
      ? null
      : (message ?? `${label} needs at least ${length} characters.`);
}

export function maxLength(length: number, message?: string): Rule {
  return (value, { label }) =>
    value.length <= length ? null : (message ?? `${label} can be at most ${length} characters.`);
}

export function pattern(regex: RegExp, message: string): Rule {
  return (value) => (isEmpty(value) || regex.test(value.trim()) ? null : message);
}

/** The value must equal another field's, for "type the password again" fields. */
export function matches(otherField: string, message: string): Rule {
  return (value, { values }) => (isEmpty(value) || value === values[otherField] ? null : message);
}

/** A 24-hour time like 09:30. */
export function time(message = "Enter a time like 09:30 or 17:00."): Rule {
  return pattern(/^([01]\d|2[0-3]):[0-5]\d$/, message);
}

/** A whole number within a range. */
export function wholeNumber(min: number, max: number, message?: string): Rule {
  return (value, { label }) => {
    if (isEmpty(value)) return null;
    const number = Number(value);
    return Number.isInteger(number) && number >= min && number <= max
      ? null
      : (message ?? `${label} must be a whole number from ${min} to ${max}.`);
  };
}

function lower(label: string) {
  return label.charAt(0).toLowerCase() + label.slice(1);
}

/** A 6-digit code from an authenticator app. Spaces are ignored, since apps show "123 456". */
export function sixDigitCode(
  message = "Enter the 6 digits shown in your authenticator app.",
): Rule {
  return (value) => (isEmpty(value) || /^\d{6}$/.test(value.replace(/\s/g, "")) ? null : message);
}
