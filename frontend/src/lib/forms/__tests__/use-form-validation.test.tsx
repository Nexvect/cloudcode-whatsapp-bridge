import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { ErrorSummary, FormError, TextField } from "@/components/ui/form";
import { ApiError } from "@/lib/api/client";
import { email, phone, required } from "@/lib/forms/rules";
import { mapServerError, useFormValidation, type FieldSpec } from "@/lib/forms/use-form-validation";

const FIELDS: Record<string, FieldSpec> = {
  name: { label: "Name", rules: [required("Enter a name.")] },
  email: { label: "Email", rules: [email()] },
  phone: { label: "Phone", rules: [phone()], serverKeys: ["phones.0.number"] },
};

function Form({ onValid, serverError = null }: { onValid: () => void; serverError?: unknown }) {
  const v = useFormValidation({ fields: FIELDS, serverError });
  return (
    <form {...v.formProps} onSubmit={v.handleSubmit(onValid)}>
      <ErrorSummary problems={v.problems} focusKey={v.focusKey} />
      <TextField label="Name" {...v.field("name")} />
      <TextField label="Email" {...v.field("email")} />
      <TextField label="Phone" {...v.field("phone")} />
      <FormError error={v.otherError} />
      <button type="submit">Save</button>
    </form>
  );
}

const validation422 = (errors: { loc: (string | number)[]; msg: string; type: string }[]) =>
  new ApiError(422, "VALIDATION_ERROR", "Request validation failed.", "req_1", { errors });

describe("useFormValidation", () => {
  it("doesn't flag an empty field on blur, only on submit", () => {
    render(<Form onValid={vi.fn()} />);
    fireEvent.blur(screen.getByLabelText("Name"));
    expect(screen.queryByText("Enter a name.")).toBeNull();
  });

  it("flags a wrong value on blur, then clears it as soon as it is fixed", () => {
    render(<Form onValid={vi.fn()} />);
    const input = screen.getByLabelText("Email");
    fireEvent.change(input, { target: { value: "ada@" } });
    // Typing alone shows nothing yet.
    expect(screen.queryByText(/name@example\.com/)).toBeNull();
    fireEvent.blur(input);
    expect(screen.getByText(/name@example\.com/)).toBeTruthy();
    expect(input.getAttribute("aria-invalid")).toBe("true");
    fireEvent.change(input, { target: { value: "ada@example.com" } });
    expect(screen.queryByText(/name@example\.com/)).toBeNull();
  });

  it("on a bad submit, lists every problem, moves focus to the list and marks the title", async () => {
    document.title = "Contacts";
    const onValid = vi.fn();
    render(<Form onValid={onValid} />);
    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "123" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onValid).not.toHaveBeenCalled();
    const summary = await screen.findByRole("alert", { name: "Fix these to continue" });
    expect(summary.textContent).toContain("Enter a name.");
    expect(summary.textContent).toMatch(/country code/);
    await waitFor(() => expect(document.activeElement).toBe(summary));
    expect(document.title).toBe("Error: Contacts");

    // Each problem links to its field, and following it focuses the field.
    fireEvent.click(screen.getByRole("link", { name: "Enter a name." }));
    expect(document.activeElement).toBe(screen.getByLabelText("Name"));
  });

  it("keeps what was typed and calls through once everything is fine", () => {
    const onValid = vi.fn();
    render(<Form onValid={onValid} />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Ada" } });
    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "+44 7700 900123" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onValid).toHaveBeenCalledTimes(1);
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Ada");
  });

  it("puts the server's 422 errors on the right fields and hides one once it is edited", () => {
    function WithServer() {
      const [error] = useState(() =>
        validation422([
          { loc: ["body", "phones", 0, "number"], msg: "value is not a valid phone", type: "x" },
          {
            loc: ["body", "display_name"],
            msg: "String should have at most 200 characters",
            type: "x",
          },
        ]),
      );
      return <Form onValid={vi.fn()} serverError={error} />;
    }
    render(<WithServer />);
    const phoneInput = screen.getByLabelText("Phone");
    expect(phoneInput.getAttribute("aria-invalid")).toBe("true");
    // The unmatched field goes in the summary with its label.
    expect(screen.getByRole("alert").textContent).toMatch(/Display name/);
    fireEvent.change(phoneInput, { target: { value: "+44 7700 900123" } });
    expect(phoneInput.getAttribute("aria-invalid")).not.toBe("true");
  });
});

describe("mapServerError", () => {
  it("matches the full path, then server keys, then the last part", () => {
    const fields: Record<string, FieldSpec> = {
      email: { label: "Email" },
      phone: { label: "Phone", serverKeys: ["phones.0.number"] },
      name: { label: "Name" },
    };
    const result = mapServerError(
      validation422([
        { loc: ["body", "email"], msg: "bad email", type: "x" },
        { loc: ["body", "phones", 0, "number"], msg: "bad phone", type: "x" },
        { loc: ["body", "profile", "name"], msg: "too long", type: "x" },
        { loc: ["body", "timezone"], msg: "unknown", type: "x" },
      ]),
      fields,
    );
    expect(Object.keys(result.fieldErrors).sort()).toEqual(["email", "name", "phone"]);
    expect(result.unmatched).toHaveLength(1);
    expect(result.unmatched[0]?.message).toMatch(/^Timezone: /i);
  });

  it("returns nothing for no error", () => {
    expect(mapServerError(null, {})).toEqual({ fieldErrors: {}, unmatched: [], problems: [] });
  });
});
