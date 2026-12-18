import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmProvider } from "@/components/ui/confirm";
import { WhatsAppAccounts } from "@/features/whatsapp/whatsapp-accounts";

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({ organizationId: "org1", can: () => true }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const phone = {
  id: "p1",
  messaging_account_id: "a1",
  meta_phone_number_id: "300",
  display_phone_number: "+92 300 0000000",
  verified_name: "Fake Shoes",
  meta_status: "CONNECTED",
  quality_rating: "GREEN",
  platform_type: "CLOUD_API",
  messaging_limit_tier: null,
  is_coexistence: true,
  max_messages_per_second: 20,
  status: "active",
  sending_paused: false,
  coexistence_sync_state: "requested",
  coexistence_sync_deadline_at: null,
  synced_at: null,
};

const connection = (overrides: Record<string, unknown>) => ({
  id: "c1",
  state: "active",
  mode: "coexistence",
  next_action: "Ready. You can send and receive messages.",
  is_working: false,
  granted_scopes: [],
  token_expires_at: null,
  token_last_validated_at: null,
  last_error_code: null,
  last_error_message: null,
  created_at: "2026-12-17T00:00:00Z",
  state_changed_at: null,
  activated_at: null,
  disconnected_at: null,
  messaging_accounts: [
    {
      id: "a1",
      connection_id: "c1",
      meta_waba_id: "200",
      name: "Fake WABA",
      business_name: "Fake Shoes",
      status: "active",
      webhook_verified_at: "2026-12-17T00:00:00Z",
      assets_synced_at: null,
      templates_synced_at: null,
      last_sync_error: null,
      phone_numbers: [phone],
    },
  ],
  ...overrides,
});

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmProvider>
        <WhatsAppAccounts />
      </ConfirmProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("WhatsAppAccounts", () => {
  it("shows states, next actions, errors and Coexistence details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/signup-config"))
          return json(200, {
            configured: true,
            mode: "fake",
            app_id: null,
            config_id: null,
            graph_api_version: "v27.0",
            embedded_signup_version: "v5",
          });
        if (url.endsWith("/connections"))
          return json(200, [
            connection({}),
            connection({
              id: "c2",
              state: "action_required",
              mode: "standard",
              next_action: "Fix the problem shown, then reconnect or check again.",
              last_error_message: "No WhatsApp Business Account was shared with us.",
              messaging_accounts: [],
            }),
          ]);
        if (url.endsWith("/templates")) return json(200, []);
        return json(404, {});
      }),
    );
    renderPage();
    expect(await screen.findByText("Active")).toBeInTheDocument();
    expect(screen.getByText("Action required")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("No WhatsApp Business Account was shared");
    expect(screen.getByText(/Coexistence · max 20\/s · history sync running/)).toBeInTheDocument();
    expect(screen.getByText(/About Coexistence/)).toBeInTheDocument();
    expect(screen.getByText(/pretend Meta is used/)).toBeInTheDocument();
  });

  it("runs the connect flow with the fake Meta", async () => {
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : null });
        if (url.endsWith("/signup-config"))
          return json(200, {
            configured: true,
            mode: "fake",
            app_id: null,
            config_id: null,
            graph_api_version: "v27.0",
            embedded_signup_version: "v5",
          });
        if (url.endsWith("/connections")) return json(200, []);
        if (url.endsWith("/onboarding-sessions"))
          return json(201, {
            session_id: "s1",
            connection_id: "c1",
            state: "n".repeat(43),
            expires_at: "2026-12-17T01:00:00Z",
          });
        if (url.endsWith("/complete")) return json(202, connection({ state: "code_received" }));
        return json(404, {});
      }),
    );
    renderPage();
    const button = await screen.findByRole("button", { name: "Connect WhatsApp" });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/complete"))).toBe(true));
    const complete = calls.find((c) => c.url.endsWith("/onboarding-sessions/s1/complete"));
    expect(complete?.body).toMatchObject({ state: "n".repeat(43), event: "FINISH" });
    expect((complete?.body as { code: string }).code).toMatch(/^fake-standard-/);
  });
});
