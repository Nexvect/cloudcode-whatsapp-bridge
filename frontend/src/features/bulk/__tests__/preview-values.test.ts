import { expect, it } from "vitest";

import { fillBody, previewValues } from "@/features/bulk/job-form";

it("previews fixed text as typed and contact values as stand-ins", () => {
  const values = previewValues(
    [
      { source: "contact_name", value: "", key: "", fallback: "" },
      { source: "custom_field", value: "", key: "city", fallback: "" },
      { source: "text", value: "20%", key: "", fallback: "" },
      { source: "custom_field", value: "", key: "", fallback: "" },
    ],
    (key) => (key === "city" ? "City" : undefined),
  );
  expect(values).toEqual(["[Contact name]", "[City]", "20%", "{{4}}"]);
  expect(fillBody("Hi {{1}} in {{2}}, {{3}} off. {{4}}", values)).toBe(
    "Hi [Contact name] in [City], 20% off. {{4}}",
  );
});
