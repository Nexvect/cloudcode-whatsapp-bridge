import { describe, expect, it } from "vitest";

import type { CustomField } from "@/features/contacts/api";
import { keyFromLabel } from "@/features/contacts/fields";
import {
  buildMapping,
  formatBytes,
  mappingProblems,
  rowProblem,
  targetOptions,
} from "@/features/contacts/mapping";

const field = (key: string, archived = false): CustomField => ({
  id: key,
  key,
  label: key.toUpperCase(),
  field_type: "text",
  archived_at: archived ? "2026-12-17T00:00:00Z" : null,
});

describe("targetOptions", () => {
  it("lists built-in fields, then active custom fields only", () => {
    const values = targetOptions([field("city"), field("old", true)]).map((o) => o.value);
    expect(values).toContain("phone");
    expect(values).toContain("custom:city");
    expect(values).not.toContain("custom:old");
  });
});

describe("mappingProblems", () => {
  it("asks for a phone column", () => {
    expect(mappingProblems({ Name: "display_name" })).toEqual([
      "Choose the column that holds phone numbers. Every contact needs one.",
    ]);
  });

  it("allows several phone columns and ignored columns", () => {
    expect(mappingProblems({ Mobile: "phone", Work: "phone", A: "ignore", B: "ignore" })).toEqual(
      [],
    );
  });

  it("refuses the same field twice", () => {
    expect(
      mappingProblems({ Phone: "phone", First: "display_name", Last: "display_name" }),
    ).toEqual(['Only one column can go to "Name".']);
  });
});

describe("buildMapping", () => {
  it("upper-cases the country and leaves an empty one out", () => {
    const columns = { Phone: "phone" };
    expect(
      buildMapping({ columns, updateExisting: false, defaultCountry: " pk ", tagIds: ["t1"] }),
    ).toEqual({
      columns,
      options: { update_existing: false, default_country: "PK", tag_ids: ["t1"] },
    });
    expect(
      buildMapping({ columns, updateExisting: true, defaultCountry: "", tagIds: [] }).options
        ?.default_country,
    ).toBeNull();
  });
});

describe("rowProblem", () => {
  it("explains known codes and names unknown ones", () => {
    expect(rowProblem("PHONE_NEEDS_COUNTRY")).toMatch(/default country/);
    expect(rowProblem("SOMETHING_NEW")).toBe(
      "This row couldn't be imported. Check its values and try again.",
    );
    expect(rowProblem(null)).toBe("");
  });
});

describe("formatBytes", () => {
  it("picks a readable unit", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3.0 MB");
  });
});

describe("keyFromLabel", () => {
  it("turns a label into the key a new field gets", () => {
    expect(keyFromLabel("Order count")).toBe("order_count");
    expect(keyFromLabel("  2nd   Address! ")).toBe("nd_address");
    expect(keyFromLabel("Café")).toBe("cafe");
    expect(keyFromLabel("x".repeat(80))).toHaveLength(64);
  });
});
