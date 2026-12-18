import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { StatusPanel } from "@/features/system-status/components/status-panel";

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <StatusPanel />
    </QueryClientProvider>,
  );
}

function respondWith(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status })));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StatusPanel", () => {
  it("shows healthy dependencies", async () => {
    respondWith(200, { status: "ok", checks: { database: "ok", redis: "ok" } });
    renderPanel();
    expect(await screen.findByText("All systems operational")).toBeInTheDocument();
    expect(screen.getByText("Queue (Redis)")).toBeInTheDocument();
    expect(screen.getByText(/Last checked at/)).toBeInTheDocument();
  });

  it("shows a degraded state when the backend reports 503", async () => {
    respondWith(503, { status: "error", checks: { database: "ok", redis: "error" } });
    renderPanel();
    expect(await screen.findByText("Some systems are down")).toBeInTheDocument();
  });
});
