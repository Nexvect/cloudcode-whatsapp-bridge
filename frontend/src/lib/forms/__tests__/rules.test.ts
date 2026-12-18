import { describe, expect, it } from "vitest";

import {
  email,
  matches,
  maxLength,
  minLength,
  phone,
  phoneDigits,
  required,
  sixDigitCode,
  time,
  wholeNumber,
} from "@/lib/forms/rules";

const context = (values: Record<string, string> = {}) => ({ label: "Full name", values });

describe("form rules", () => {
  it("asks for a required field in plain words", () => {
    expect(required()("  ", context())).toBe("Fill in full name.");
    expect(required("Enter your email.")("", context())).toBe("Enter your email.");
    expect(required()("Ada", context())).toBeNull();
  });

  it("leaves empty optional fields alone", () => {
    for (const rule of [
      email(),
      phone(),
      minLength(3),
      time(),
      wholeNumber(1, 5),
      sixDigitCode(),
    ]) {
      expect(rule("", context())).toBeNull();
    }
  });

  it("checks email addresses", () => {
    expect(email()("ada@example", context())).toMatch(/name@example\.com/);
    expect(email()(" ada@example.com ", context())).toBeNull();
  });

  it("ignores spaces, dashes and brackets in phone numbers", () => {
    expect(phoneDigits("+44 (0) 7700-900.123")).toBe("+4407700900123");
    expect(phone()("+44 7700 900123", context())).toBeNull();
    expect(phone()("(555) 010-9999", context())).toBeNull();
    expect(phone()("12345", context())).toMatch(/country code/);
    expect(phone()("+44 77OO", context())).toMatch(/country code/);
  });

  it("checks lengths", () => {
    expect(minLength(12)("short", context())).toMatch(/12/);
    expect(minLength(3)("abc", context())).toBeNull();
    expect(maxLength(3)("abcd", context())).toMatch(/3/);
  });

  it("compares with another field", () => {
    const rule = matches("password", "The passwords don't match.");
    expect(rule("a", context({ password: "b" }))).toBe("The passwords don't match.");
    expect(rule("a", context({ password: "a" }))).toBeNull();
  });

  it("checks times, whole numbers and codes", () => {
    expect(time()("9:30", context())).not.toBeNull();
    expect(time()("09:30", context())).toBeNull();
    expect(time()("24:00", context())).not.toBeNull();
    expect(wholeNumber(1, 10)("11", context())).not.toBeNull();
    expect(wholeNumber(1, 10)("2.5", context())).not.toBeNull();
    expect(wholeNumber(1, 10)("10", context())).toBeNull();
    expect(sixDigitCode()("123 456", context())).toBeNull();
    expect(sixDigitCode()("12345", context())).not.toBeNull();
  });
});
