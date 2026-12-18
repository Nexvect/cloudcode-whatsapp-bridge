import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/client";
import {
  describeError,
  errorMessage,
  fieldErrorsFrom,
  fieldLabel,
  friendlyFieldMessage,
} from "@/lib/api/error-message";

const api = (
  status: number,
  code: string,
  message: string,
  details: Record<string, unknown> = {},
  requestId: string | null = "req_123",
) => new ApiError(status, code, message, requestId, details);

afterEach(() => vi.unstubAllGlobals());

describe("describeError", () => {
  it("keeps a domain message that is already written for people", () => {
    const error = api(409, "PHONE_IN_USE", "This phone number already belongs to another contact.");
    expect(describeError(error)).toEqual({
      message: "This phone number already belongs to another contact.",
      fieldErrors: {},
      retryable: false,
      requestId: "req_123",
    });
  });

  it("replaces technical wording by code", () => {
    expect(
      errorMessage(
        api(403, "PERMISSION_DENIED", "You do not have permission to perform this action."),
      ),
    ).toBe("You don't have permission to do this. Ask an admin if you need it.");
    expect(
      errorMessage(api(409, "IDEMPOTENCY_KEY_REUSED", "This Idempotency-Key was already used.")),
    ).toBe("This was already sent. Refresh to see the latest.");
  });

  it("never shows a server error's own text, and marks it as worth retrying", () => {
    const result = describeError(api(500, "INTERNAL_ERROR", "Traceback (most recent call last)"));
    expect(result.message).toBe("Something went wrong on our side. Try again in a moment.");
    expect(result.retryable).toBe(true);
    expect(describeError(api(502, "BAD_GATEWAY", "Bad Gateway")).message).toBe(
      "Something went wrong on our side. Try again in a moment.",
    );
  });

  it("turns a bare HTTP phrase into advice by status", () => {
    expect(errorMessage(api(403, "FORBIDDEN", "Forbidden"))).toBe(
      "You don't have permission to do this. Ask an admin if you need it.",
    );
    expect(errorMessage(api(400, "BAD_REQUEST", "Bad Request"))).toBe(
      "This page is out of date. Refresh it and try again.",
    );
  });

  it("says a missing item may have been deleted", () => {
    expect(errorMessage(api(404, "CONTACT_NOT_FOUND", "Contact not found."))).toBe(
      "Contact not found. It may have been deleted.",
    );
    expect(errorMessage(api(404, "NOT_FOUND", "Not Found"))).toBe(
      "We couldn't find this. It may have been deleted or moved.",
    );
  });

  it("explains a reason sent with a generic code", () => {
    const csv = api(422, "IMPORT_FILE_INVALID", "The file could not be read.", {
      reason: "CSV_NOT_UTF8",
    });
    expect(errorMessage(csv)).toMatch(/save it as "CSV UTF-8"/);
    const window = api(422, "MESSAGE_NOT_SENDABLE", "This message cannot be sent.", {
      reason: "window_closed",
    });
    expect(errorMessage(window)).toBe(
      "The 24-hour reply window has closed. Send an approved template instead.",
    );
    const template = api(422, "MESSAGE_NOT_SENDABLE", "x", { reason: "template_something_new" });
    expect(errorMessage(template)).toBe("This template can't be sent right now. Pick another one.");
  });

  it("rate limits get a wait-and-retry message", () => {
    const result = describeError(api(429, "RATE_LIMITED", "Too many attempts."));
    expect(result.message).toBe("Too many attempts. Wait a minute and try again.");
    expect(result.retryable).toBe(true);
  });

  it("lists field problems of a 422 in plain words", () => {
    const error = api(422, "VALIDATION_ERROR", "The request is not valid.", {
      errors: [
        { loc: ["body", "name"], msg: "Field required", type: "missing" },
        {
          loc: ["body", "quiet_hours", "start"],
          msg: "Value error, use 24-hour HH:MM",
          type: "value_error",
        },
      ],
    });
    const result = describeError(error);
    expect(result.fieldErrors).toEqual({
      name: "This is required.",
      "quiet_hours.start": "Enter a time like 09:30 or 17:00.",
    });
    expect(result.message).toBe("Name: This is required. Start: Enter a time like 09:30 or 17:00.");
    expect(result.retryable).toBe(false);
  });

  it("keeps a custom validation message", () => {
    const error = api(
      422,
      "VALIDATION_ERROR",
      "The period's first day must not be after its last day.",
    );
    expect(errorMessage(error)).toBe("The period's first day must not be after its last day.");
    expect(errorMessage(api(422, "VALIDATION_ERROR", "The request is not valid."))).toBe(
      "Some details need fixing. Check the form and try again.",
    );
  });

  it("tells offline from unreachable from an unknown bug", () => {
    expect(errorMessage(new TypeError("Failed to fetch"))).toBe(
      "We couldn't reach the server. Check your connection and try again.",
    );
    expect(errorMessage(new Error("x is undefined"))).toBe(
      "Something went wrong. Try again, and refresh the page if it keeps happening.",
    );
    vi.stubGlobal("navigator", { onLine: false });
    expect(describeError(new TypeError("Failed to fetch"))).toMatchObject({
      message: "You seem to be offline. Check your connection and try again.",
      retryable: true,
      requestId: null,
    });
  });
});

describe("field messages", () => {
  it.each([
    ["missing", "Field required", "This is required."],
    ["string_too_short", "String should have at least 1 character", "This can't be empty."],
    ["string_too_short", "String should have at least 8 characters", "Use at least 8 characters."],
    [
      "string_too_long",
      "String should have at most 120 characters",
      "Keep this to 120 characters or fewer.",
    ],
    ["greater_than_equal", "Input should be greater than or equal to 1", "Enter 1 or more."],
    ["less_than_equal", "Input should be less than or equal to 100", "Enter 100 or less."],
    ["int_parsing", "Input should be a valid integer", "Enter a whole number."],
    ["enum", "Input should be 'a' or 'b'", "Choose one of the options."],
    [
      "uuid_parsing",
      "Input should be a valid UUID",
      "This page is out of date. Refresh it and try again.",
    ],
    [
      "value_error",
      "value is not a valid email address: An email address must have an @-sign.",
      "Enter a valid email address, like name@example.com.",
    ],
    [
      "value_error",
      "Value error, start and end must differ",
      "The start and end times can't be the same.",
    ],
    ["value_error", "Value error, something new", "Something new."],
  ])("%s / %s", (type, msg, expected) => {
    expect(friendlyFieldMessage(type, msg)).toBe(expected);
  });

  it("drops pydantic's internal location parts and keeps the first error per field", () => {
    expect(
      fieldErrorsFrom({
        errors: [
          {
            loc: ["body", "steps", 0, "function-after[check(), Step]", "body"],
            msg: "Field required",
            type: "missing",
          },
          { loc: ["body", "steps", 0, "body"], msg: "x", type: "string_too_short" },
          { loc: [], msg: "Value error, a rule is listed twice", type: "value_error" },
        ],
      }),
    ).toEqual({
      "steps.0.body": "This is required.",
      _: "A rule appears twice. Refresh and try again.",
    });
  });

  it("labels a field path", () => {
    expect(fieldLabel("steps.0.time_zone")).toBe("Time zone");
    expect(fieldLabel("team_id")).toBe("Team");
    expect(fieldLabel("_")).toBe("");
  });
});
