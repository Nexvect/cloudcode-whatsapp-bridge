import { describe, expect, it } from "vitest";

import { fakeSignupResult } from "@/features/whatsapp/connect-flow";
import { isMetaOrigin, parseSignupMessage } from "@/features/whatsapp/embedded-signup";

describe("parseSignupMessage", () => {
  const finish = JSON.stringify({
    type: "WA_EMBEDDED_SIGNUP",
    event: "FINISH",
    data: { messaging_account_ids: ["111"], phone_number_id: "222", is_on_biz_app: false },
  });

  it("accepts Meta's FINISH message with v5 session info", () => {
    expect(parseSignupMessage("https://www.facebook.com", finish)).toEqual({
      kind: "finish",
      event: "FINISH",
      sessionInfo: { messaging_account_ids: ["111"], phone_number_id: "222", is_on_biz_app: false },
    });
  });

  it("ignores the same message from any other origin", () => {
    expect(parseSignupMessage("https://evil.example", finish)).toBeNull();
    expect(parseSignupMessage("https://facebook.com.evil.example", finish)).toBeNull();
    expect(parseSignupMessage("http://www.facebook.com", finish)).toBeNull();
  });

  it("maps CANCEL and ERROR, and ignores unrelated SDK chatter", () => {
    const origin = "https://web.facebook.com";
    expect(
      parseSignupMessage(
        origin,
        JSON.stringify({
          type: "WA_EMBEDDED_SIGNUP",
          event: "CANCEL",
          data: { current_step: "PHONE" },
        }),
      ),
    ).toEqual({ kind: "cancel", step: "PHONE" });
    expect(
      parseSignupMessage(origin, {
        type: "WA_EMBEDDED_SIGNUP",
        event: "ERROR",
        data: { error_message: "Oops" },
      }),
    ).toEqual({ kind: "error", message: "Oops" });
    expect(parseSignupMessage(origin, "not json")).toBeNull();
    expect(parseSignupMessage(origin, { type: "something_else" })).toBeNull();
  });

  it("checks origins strictly", () => {
    expect(isMetaOrigin("https://facebook.com")).toBe(true);
    expect(isMetaOrigin("https://business.facebook.com")).toBe(true);
    expect(isMetaOrigin("https://notfacebook.com")).toBe(false);
    expect(isMetaOrigin("garbage")).toBe(false);
  });
});

describe("fake signup", () => {
  it("builds a Coexistence result for the coex scenario", () => {
    const result = fakeSignupResult("coex");
    expect(result).toMatchObject({
      kind: "finish",
      event: "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING",
      sessionInfo: { is_on_biz_app: true },
    });
    expect(result.kind === "finish" && result.code.startsWith("fake-coex-")).toBe(true);
  });
});
