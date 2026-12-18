import { describe, expect, it } from "vitest";

import {
  conditionTypesFor,
  describeAction,
  describeCondition,
  describeRule,
  moveRule,
  newAction,
  newCondition,
  ruleProblems,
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

describe("ruleProblems", () => {
  const draft = {
    name: "Welcome",
    trigger: "message_received" as const,
    noReplyMinutes: "",
    cooldownSeconds: "600",
    conditions: [],
    actions: [{ type: "reply_text" as const, text: "Hi" }],
  };

  it("finds nothing wrong with a complete rule", () => {
    expect(ruleProblems(draft)).toEqual([]);
  });

  it("lists every problem in page order, each pointing at what to fix", () => {
    const problems = ruleProblems(
      {
        ...draft,
        name: " ",
        trigger: "no_reply",
        noReplyMinutes: "0",
        cooldownSeconds: "-1",
        conditions: [newCondition("keywords"), { type: "contact_tags", tag_ids: [], match: "any" }],
        actions: [
          { type: "reply_text", text: "" },
          { type: "reply_template", template_id: "t1", body_parameters: [] },
          { type: "notify", message: "Look", user_ids: [], team_ids: [] },
        ],
      },
      () => true,
    );
    expect(problems.map((problem) => problem.fieldId)).toEqual([
      "rule-name",
      "rule-no-reply-minutes",
      "rule-condition-0",
      "rule-condition-1",
      "rule-action-0",
      "rule-action-2",
      "rule-actions",
      "rule-cooldown",
    ]);
    expect(problems[2]?.message).toBe(
      "Condition 1 (Message has keywords): add at least one keyword.",
    );
    expect(problems[6]?.message).toMatch(/one reply at most/);
  });

  it("checks opening hours like the server does", () => {
    const hours = (timezone: string, start: string, end: string) =>
      ruleProblems(
        {
          ...draft,
          conditions: [
            {
              type: "business_hours",
              timezone,
              windows: [{ days: ["mon"], start, end }],
              inside: true,
            },
          ],
        },
        (name) => name === "Asia/Karachi",
      );
    expect(hours("Asia/Karachi", "09:00", "17:00")).toEqual([]);
    expect(hours("Mars/Base", "09:00", "17:00")[0]?.message).toMatch(/time zone/);
    expect(hours("Asia/Karachi", "09:00", "09:00")[0]?.message).toMatch(/must differ/);
    expect(hours("Asia/Karachi", "9:00", "17:00")[0]?.message).toMatch(/like 09:00/);
  });

  it("asks for at least one action", () => {
    expect(ruleProblems({ ...draft, actions: [] })).toEqual([
      expect.objectContaining({ key: "actions", message: "Add at least one action." }),
    ]);
  });
});
