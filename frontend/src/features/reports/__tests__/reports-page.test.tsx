import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Reports } from "@/features/reports/reports";

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({ organizationId: "org1", can: () => true }),
}));

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

function inboxReport(opened: number, medianSeconds: number) {
  return {
    period: { first_day: "2026-12-12", last_day: "2026-12-18", timezone: "Asia/Karachi" },
    opened,
    resolved: 4,
    reopened: 0,
    inbound_messages: 30,
    outbound_messages: 25,
    first_response: { median_seconds: medianSeconds, average_seconds: 120, count: 4 },
    resolution: { median_seconds: 3600, average_seconds: 4000, count: 4 },
    days: [
      { day: "2026-12-17", opened: 2, resolved: 1, inbound_messages: 10, outbound_messages: 8 },
      { day: "2026-12-18", opened: 4, resolved: 3, inbound_messages: 20, outbound_messages: 17 },
    ],
  };
}

function renderReports(previousFirstDay: string) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url.includes("/reports/inbox"))
        return Promise.resolve(
          json(
            url.includes(`first_day=${previousFirstDay}`)
              ? inboxReport(4, 120)
              : inboxReport(6, 60),
          ),
        );
      if (url.includes("/reports/bulk"))
        return Promise.resolve(json({ runs: [], truncated: false }));
      if (url.includes("/reports/automation"))
        return Promise.resolve(json({ rules: [], failures: [] }));
      return Promise.resolve(json([]));
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Reports />
    </QueryClientProvider>,
  );
}

describe("reports page", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("shows KPI tiles compared with the previous period, and charts with a table behind them", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 18, 12));
    renderReports("2026-12-05");

    const opened = (await screen.findByText("Conversations opened")).parentElement!;
    expect(opened).toHaveTextContent("6");
    expect(within(opened).getByText("+50% vs previous period")).toHaveClass("text-success-fg");

    // Faster first response is good even though the number went down.
    const firstResponse = screen.getByText("Median first response").parentElement!;
    expect(within(firstResponse).getByText("-50% vs previous period")).toHaveClass(
      "text-success-fg",
    );

    expect(
      screen.getByRole("img", { name: /Messages per day: 2 days, In 30, Out 25/ }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Last 7 days" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByText("No bulk runs started in this period.")).toBeVisible();
  });

  it("exports the days as CSV", async () => {
    const createObjectURL = vi.fn(() => "blob:report");
    URL.createObjectURL = createObjectURL;
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    renderReports("none");

    fireEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
    expect(click).toHaveBeenCalledOnce();
    const blob = (createObjectURL.mock.calls[0] as unknown as [Blob])[0];
    expect(await blob.text()).toContain('"2026-12-18","4","3","20","17"');
    click.mockRestore();
  });
});
