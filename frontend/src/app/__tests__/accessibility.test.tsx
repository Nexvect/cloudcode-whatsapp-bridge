/**
 * Automated accessibility check (axe) on the main screens, in the light and the dark theme.
 * It fails on any "serious" or "critical" finding.
 *
 * jsdom does not lay out or paint, so axe cannot measure colour contrast here: contrast is
 * covered by the token test (`design-tokens.test.ts`) and needs a manual check in a browser.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import axe from "axe-core";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AuthLayout from "@/app/(auth)/layout";
import { ConfirmProvider } from "@/components/ui/confirm";
import { LoginForm } from "@/features/auth/login-form";
import { RuleEditor } from "@/features/automation/rule-editor";
import { AutomationRules } from "@/features/automation/rules";
import { JobEditor } from "@/features/bulk/job-editor";
import { ContactList } from "@/features/contacts/contact-list";
import { ImportWizard } from "@/features/contacts/import-wizard";
import { Home } from "@/features/home/home";
import { NotificationsPage } from "@/features/notifications/notifications";
import { Reports } from "@/features/reports/reports";
import { TeamsSettings } from "@/features/settings/teams-settings";
import { UsersSettings } from "@/features/settings/users-settings";
import { StatusPanel } from "@/features/system-status/components/status-panel";

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    me: {
      user: { full_name: "Basil Test", mfa_enabled: false },
      platform_roles: [],
      platform_permissions: [],
      memberships: [],
    },
    membership: { organization_name: "Acme", permissions: [] },
    organizationId: "org1",
    can: () => true,
    completeSignIn: vi.fn(),
  }),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
}));

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
const page = (items: unknown[]) => ({ items, next_cursor: null });

/** Plausible answers for every list the screens ask for. */
function answer(url: string): unknown {
  if (url.includes("/reports/inbox"))
    return {
      period: { first_day: "2026-12-17", last_day: "2026-12-18", timezone: "Asia/Karachi" },
      opened: 3,
      resolved: 2,
      reopened: 0,
      inbound_messages: 9,
      outbound_messages: 7,
      first_response: { median_seconds: 60, average_seconds: 90, count: 2 },
      resolution: { median_seconds: 600, average_seconds: 900, count: 2 },
      days: [
        { day: "2026-12-17", opened: 1, resolved: 1, inbound_messages: 4, outbound_messages: 3 },
        { day: "2026-12-18", opened: 2, resolved: 1, inbound_messages: 5, outbound_messages: 4 },
      ],
    };
  if (url.includes("/reports/bulk")) return { runs: [], truncated: false };
  if (url.includes("/reports/automation")) return { rules: [], failures: [] };
  if (url.includes("/health/ready")) return { status: "ok", checks: { database: "ok" } };
  if (url.includes("/automation/rules"))
    return [
      {
        id: "r1",
        name: "Pricing",
        priority: 1,
        description: null,
        trigger: "message_received",
        status: "active",
        dry_run: false,
        cooldown_seconds: 600,
        no_reply_minutes: null,
        phone_number_ids: [],
        version: 1,
        definition: { schema_version: 1, conditions: [], actions: [] },
      },
    ];
  if (/\/contacts(\?|$)/.test(url))
    return page([
      {
        id: "c1",
        display_name: "Ali Khan",
        email: null,
        status: "active",
        primary_phone: "+923001234567",
        tags: [{ id: "t1", name: "VIP", color: null }],
      },
    ]);
  if (url.includes("/notifications/preferences")) return [];
  if (url.includes("/notifications?"))
    return page([
      {
        id: "n1",
        title: "Ali Khan was assigned to you",
        body: null,
        link: "/inbox/",
        created_at: new Date().toISOString(),
        read_at: null,
      },
    ]);
  // Paged lists answer `{items, next_cursor}`; every other list is a bare array.
  if (/\/users\?/.test(url))
    return page([
      {
        membership_id: "m1",
        user_id: "u2",
        full_name: "Sara Ali",
        email: "sara@example.com",
        role: "agent",
        status: "active",
        mfa_enabled: false,
      },
    ]);
  if (/\/teams$/.test(url))
    return [{ id: "t1", name: "Sales team", is_default: true, status: "active" }];
  if (/\/(users|conversations|runs|jobs|contact-exports|contact-imports)(\?|$)/.test(url))
    return page([]);
  return [];
}

function renderScreen(ui: ReactElement) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => Promise.resolve(json(answer(String(url))))),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmProvider>
        <main>{ui}</main>
      </ConfirmProvider>
    </QueryClientProvider>,
  );
}

async function seriousFindings(container: Element) {
  const results = await axe.run(container, {
    resultTypes: ["violations"],
    rules: { "color-contrast": { enabled: false } },
  });
  return results.violations
    .filter((violation) => violation.impact === "serious" || violation.impact === "critical")
    .map(
      (violation) =>
        `${violation.id}: ${violation.help} (${violation.nodes
          .map((node) => node.target.join(" "))
          .join(", ")})`,
    );
}

const SCREENS: Array<[string, () => ReactElement, string]> = [
  [
    "sign in",
    () => (
      <AuthLayout params={Promise.resolve({})}>
        <LoginForm />
      </AuthLayout>
    ),
    "Sign in",
  ],
  ["home", () => <Home />, "Welcome, Basil"],
  ["contacts", () => <ContactList />, "Ali Khan"],
  ["automations", () => <AutomationRules />, "Pricing"],
  ["notifications", () => <NotificationsPage />, "Ali Khan was assigned to you"],
  ["system status", () => <StatusPanel />, "All systems operational"],
  ["reports", () => <Reports />, "Messages per day"],
  ["users", () => <UsersSettings />, "Sara Ali"],
  ["teams", () => <TeamsSettings />, "Sales team"],
  ["rule editor", () => <RuleEditor ruleId={null} />, "What starts the rule"],
  ["bulk job editor", () => <JobEditor jobId={null} />, "Next: Message"],
  ["contact import", () => <ImportWizard />, "Upload a CSV file"],
];

describe.each(["light", "dark"])("accessibility, %s theme", (theme) => {
  beforeEach(() => document.documentElement.classList.toggle("dark", theme === "dark"));
  afterEach(() => {
    document.documentElement.classList.remove("dark");
    vi.unstubAllGlobals();
  });

  it.each(SCREENS)("%s has no serious or critical axe findings", async (_name, ui, ready) => {
    const { container } = renderScreen(ui());
    await screen.findAllByText(ready);
    expect(await seriousFindings(container)).toEqual([]);
  });
});
