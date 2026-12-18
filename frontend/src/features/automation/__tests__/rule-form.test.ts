import { describe, expect, it } from "vitest";

import {
  conditionTypesFor,
  describeAction,
  describeCondition,
  describeRule,
  moveRule,
  newAction,
  newCondition,
  splitList,
  type Names,
} from "@/features/automation/rule-form";

const names: Names = {
  teams: new Map([["t1", "Sales"]]),
  users: new Map([["u1", "Sara"]]),
  tags: new Map([["g1", "VIP"]]),
};

describe("rule form helpers", () => {
  it("moves a rule up and down and stays inside the list", () => {
    expect(moveRule(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    expect(moveRule(["a", "b", "c"], 0, 1)).toEqual(["b", "a", "c"]);
    expect(moveRule(["a", "b", "c"], 0, -1)).toEqual(["a", "b", "c"]);
    expect(moveRule(["a", "b", "c"], 2, 5)).toEqual(["a", "b", "c"]);
  });

  it("offers only conditions a no-reply rule can check", () => {
    const types = conditionTypesFor("no_reply");
    expect(types).toContain("business_hours");
    expect(types).toContain("contact_tags");
    expect(types).not.toContain("keywords");
    expect(types).not.toContain("regex");
    expect(types).not.toContain("first_message");
    expect(conditionTypesFor("message_received")).toContain("keywords");
  });

  it("splits comma lists and drops blanks", () => {
    expect(splitList(" price , ,cost,")).toEqual(["price", "cost"]);
  });

  it("describes conditions and actions in words", () => {
    expect(
      describeCondition(
        { type: "keywords", keywords: ["price", "cost"], mode: "exact", case_sensitive: false },
        names,
      ),
    ).toBe('Message is "price" or "cost"');
    expect(describeCondition({ type: "contact_tags", tag_ids: ["g1"], match: "all" }, names)).toBe(
      "Contact has all of: VIP",
    );
    expect(describeAction({ type: "assign_team", team_id: "t1" }, names)).toBe("Move to Sales");
    expect(describeAction({ type: "assign_user", user_id: "gone" }, names)).toBe(
      "Assign to (removed)",
    );
  });

  it("gives every new condition and action the shape the API expects", () => {
    expect(newCondition("business_hours")).toMatchObject({
      type: "business_hours",
      inside: true,
      windows: [{ start: "09:00", end: "17:00" }],
    });
    expect(newAction("notify")).toEqual({
      type: "notify",
      message: "",
      user_ids: [],
      team_ids: [],
    });
  });
});

describe("describeRule", () => {
  it("says the rule as one sentence", () => {
    expect(
      describeRule({
        trigger: "message_received",
        noReplyMinutes: null,
        conditions: 0,
        actions: 1,
      }),
    ).toBe("When a customer sends a message, do 1 thing.");
    expect(
      describeRule({ trigger: "no_reply", noReplyMinutes: 30, conditions: 2, actions: 0 }),
    ).toBe(
      "When a customer waits without a reply for 30 minutes and all 2 conditions hold, do nothing yet.",
    );
  });
});
