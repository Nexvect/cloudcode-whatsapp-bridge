import { expect, it } from "vitest";

import { groupByDay } from "@/features/notifications/notifications";

it("puts notifications under day headings, newest first", () => {
  const now = new Date("2026-12-18T15:00:00");
  const groups = groupByDay(
    [
      { id: "a", created_at: "2026-12-18T10:00:00" },
      { id: "b", created_at: "2026-12-18T08:00:00" },
      { id: "c", created_at: "2026-12-17T20:00:00" },
      { id: "d", created_at: "2026-12-01T09:00:00" },
    ],
    now,
  );
  expect(groups.map((group) => group.label).slice(0, 2)).toEqual(["Today", "Yesterday"]);
  expect(groups.map((group) => group.items.map((item) => item.id))).toEqual([
    ["a", "b"],
    ["c"],
    ["d"],
  ]);
});
