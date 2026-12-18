import { describe, expect, it } from "vitest";

import { formatDuration, isoDay, lastDays } from "@/features/reports/api";
import { describeCounts } from "@/features/reports/reports";

describe("report helpers", () => {
  it("formats durations for people", () => {
    expect(formatDuration(null)).toBe("—");
    expect(formatDuration(42)).toBe("42s");
    expect(formatDuration(95)).toBe("1m 35s");
    expect(formatDuration(7_300)).toBe("2h 1m");
    expect(formatDuration(3 * 86_400 + 3_600)).toBe("3d 1h");
  });

  it("builds a period ending today", () => {
    const today = new Date(2026, 11, 18);
    expect(lastDays(7, today)).toEqual({ firstDay: "2026-12-12", lastDay: "2026-12-18" });
    expect(isoDay(new Date(2026, 0, 5))).toBe("2026-01-05");
  });

  it("describes counts", () => {
    expect(describeCounts({})).toBe("—");
    expect(describeCounts({ needs_attention: 2, active: 1 })).toBe("needs attention 2 · active 1");
  });
});
