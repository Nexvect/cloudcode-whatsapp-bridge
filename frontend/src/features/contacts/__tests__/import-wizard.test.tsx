import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ImportWizard } from "@/features/contacts/import-wizard";
import { ConfirmProvider } from "@/components/ui/confirm";

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({ organizationId: "org1", can: () => true }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const uploaded = {
  id: "imp1",
  state: "uploaded",
  filename: "people.csv",
  size_bytes: 120,
  headers: ["Full name", "Mobile"],
  total_rows: 2,
  mapping: null,
  options: null,
  processed_rows: 0,
  created_count: 0,
  updated_count: 0,
  skipped_count: 0,
  failed_count: 0,
  error_code: null,
  created_at: "2026-12-17T00:00:00Z",
  queued_at: null,
  started_at: null,
  finished_at: null,
  suggested_mapping: { "Full name": "display_name", Mobile: "phone" },
};

type Call = { url: string; init: RequestInit };

function stubApi(routes: (call: Call) => Response | undefined) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init: RequestInit) => {
      const call = { url, init };
      calls.push(call);
      const response = routes(call);
      if (response) return Promise.resolve(response);
      if (url.includes("/contact-imports")) return Promise.resolve(json(200, { items: [] }));
      return Promise.resolve(json(200, []));
    }),
  );
  return calls;
}

function renderWizard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmProvider>
        <ImportWizard />
      </ConfirmProvider>
    </QueryClientProvider>,
  );
}

async function uploadFile() {
  const file = new File(["Full name,Mobile\nAli,+923001234567\n"], "people.csv", {
    type: "text/csv",
  });
  fireEvent.change(screen.getByLabelText("CSV file"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "Upload" }));
  await screen.findByText("Choose where each column goes");
  return file;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ImportWizard", () => {
  it("uploads the raw file, previews with the mapping, then starts", async () => {
    const calls = stubApi(({ url, init }) => {
      if (init?.method === "POST" && url.endsWith("/contact-imports?filename=people.csv")) {
        return json(201, uploaded);
      }
      if (url.endsWith("/imp1/preview")) {
        return json(200, {
          rows: [
            { row_number: 2, outcome: "created", values: { phone: "+923001234567" } },
            {
              row_number: 3,
              outcome: "failed",
              error_code: "PHONE_NEEDS_COUNTRY",
              column: "Mobile",
              values: {},
            },
          ],
        });
      }
      if (url.endsWith("/imp1/start")) return json(200, { ...uploaded, state: "queued" });
      if (url.endsWith("/contact-imports/imp1")) {
        return json(200, { ...uploaded, state: "completed", processed_rows: 2 });
      }
      return undefined;
    });
    renderWizard();
    const file = await uploadFile();

    const upload = calls.find((call) => call.init?.method === "POST")!;
    expect(upload.init.body).toBe(file);
    expect(new Headers(upload.init.headers).get("Content-Type")).toBe("text/csv");
    // The backend's suggestion is pre-selected.
    expect(screen.getByLabelText("Mobile")).toHaveValue("phone");

    // Start only exists on the review step, after a preview.
    expect(screen.queryByRole("button", { name: "Start import" })).not.toBeInTheDocument();
    const steps = screen.getByRole("navigation", { name: "Import steps" });
    expect(steps.querySelector('[aria-current="step"]')).toHaveTextContent("Match columns");
    fireEvent.change(screen.getByLabelText("Default country"), { target: { value: "pk" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByText(/no country code/)).toBeInTheDocument();
    const preview = calls.find((call) => call.url.endsWith("/preview"))!;
    expect(JSON.parse(preview.init.body as string)).toEqual({
      columns: { "Full name": "display_name", Mobile: "phone" },
      options: { update_existing: true, default_country: "PK", tag_ids: [] },
    });

    expect(screen.getByText(/1 new, 0 updated, 0 skipped, 1 failing/)).toBeInTheDocument();
    expect(steps.querySelector('[aria-current="step"]')).toHaveTextContent("Review");

    // Back keeps what was chosen.
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByLabelText("Default country")).toHaveValue("pk");
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    fireEvent.click(await screen.findByRole("button", { name: "Start import" }));
    expect(await screen.findByText("Import finished.")).toBeInTheDocument();
    const start = calls.find((call) => call.url.endsWith("/start"))!;
    expect(JSON.parse(start.init.body as string)).toEqual({
      columns: { "Full name": "display_name", Mobile: "phone" },
      options: { update_existing: true, default_country: "PK", tag_ids: [] },
    });
  });

  it("downloads the rows that failed as a CSV error report", async () => {
    stubApi(({ url }) => {
      if (url.includes("/contact-imports/imp1/errors")) {
        return json(200, {
          items: [{ row_number: 3, column: "Mobile", error_code: "PHONE_NEEDS_COUNTRY" }],
          next_cursor: null,
        });
      }
      if (url.endsWith("/contact-imports/imp1")) {
        return json(200, { ...uploaded, state: "completed", processed_rows: 2, failed_count: 1 });
      }
      if (url.includes("/contact-imports")) {
        return json(200, {
          items: [{ ...uploaded, state: "completed", processed_rows: 2, failed_count: 1 }],
          next_cursor: null,
        });
      }
      return undefined;
    });
    const createObjectURL = vi.fn((blob: Blob) => {
      void blob;
      return "blob:errors";
    });
    URL.createObjectURL = createObjectURL;
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    renderWizard();
    fireEvent.click(await screen.findByRole("button", { name: "Details for people.csv" }));
    fireEvent.click(await screen.findByRole("button", { name: "Download error report" }));
    expect(click).toHaveBeenCalled();
    const text = await createObjectURL.mock.calls[0]![0].text();
    expect(text.split("\r\n")[0]).toBe('"Row","Column","Problem"');
    expect(text).toContain('"3","Mobile"');
    click.mockRestore();
  });

  it("explains a mapping without a phone column before sending it", async () => {
    stubApi(({ init }) => (init?.method === "POST" ? json(201, uploaded) : undefined));
    renderWizard();
    await uploadFile();
    fireEvent.change(screen.getByLabelText("Mobile"), { target: { value: "ignore" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/holds phone numbers/);
    expect(screen.getByRole("button", { name: "Preview" })).toBeDisabled();
  });

  it("offers to upload the same file again after a duplicate warning", async () => {
    const calls = stubApi(({ url, init }) => {
      if (init?.method !== "POST") return undefined;
      if (url.includes("allow_duplicate=true")) return json(201, uploaded);
      return json(409, {
        error: {
          code: "IMPORT_DUPLICATE_FILE",
          message: "This file was already uploaded.",
          details: {},
          request_id: null,
        },
      });
    });
    renderWizard();
    const file = new File(["Mobile\n1\n"], "people.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("CSV file"), { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: "Upload" }));
    fireEvent.click(await screen.findByRole("button", { name: "Upload it again anyway" }));
    await screen.findByText("Choose where each column goes");
    await waitFor(() =>
      expect(calls.some((call) => call.url.includes("allow_duplicate=true"))).toBe(true),
    );
  });
});
