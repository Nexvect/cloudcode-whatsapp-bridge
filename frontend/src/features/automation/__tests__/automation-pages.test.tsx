import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmProvider } from "@/components/ui/confirm";
import type { Execution, Rule } from "@/features/automation/api";
import { ExecutionLog } from "@/features/automation/executions";
import { RuleEditor } from "@/features/automation/rule-editor";
import { AutomationRules } from "@/features/automation/rules";

const auth = vi.hoisted(() => ({ permissions: ["automation.read", "automation.manage"] }));
const push = vi.hoisted(() => vi.fn());

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    organizationId: "org1",
    can: (permission: string) => auth.permissions.includes(permission),
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const rule = (id: string, name: string, priority: number, extra: Partial<Rule> = {}): Rule => ({
  id,
  name,
  priority,
  description: null,
  trigger: "message_received",
  status: "active",
  dry_run: false,
  cooldown_seconds: 600,
  no_reply_minutes: null,
  phone_number_ids: [],
  version: 1,
  definition: {
    schema_version: 1,
    conditions: [
      { type: "keywords", keywords: ["price"], mode: "contains", case_sensitive: false },
    ],
    actions: [{ type: "assign_team", team_id: "t1" }],
  },
  created_at: "2026-12-17T00:00:00Z",
  updated_at: "2026-12-17T00:00:00Z",
  created_by_user_id: null,
  updated_by_user_id: null,
  ...extra,
});

/** Answers the lookups every automation page makes, plus whatever `routes` adds. */
function stubFetch(routes: (url: string, init?: RequestInit) => Response | undefined) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    const answer = routes(url, init);
    if (answer) return Promise.resolve(answer);
    if (url.endsWith("/teams"))
      return Promise.resolve(json(200, [{ id: "t1", name: "Sales", status: "active" }]));
    if (url.includes("/users?"))
      return Promise.resolve(json(200, { items: [], next_cursor: null }));
    return Promise.resolve(json(200, []));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmProvider>{children}</ConfirmProvider>
    </QueryClientProvider>,
  );
}

const bodyOf = (fetchMock: ReturnType<typeof vi.fn>, method: string, path: string) => {
  const call = fetchMock.mock.calls.find(
    ([url, init]) =>
      String(url).includes(path) && (init as RequestInit | undefined)?.method === method,
  );
  return call ? JSON.parse(String((call[1] as RequestInit).body)) : undefined;
};

afterEach(() => {
  vi.unstubAllGlobals();
  push.mockReset();
  auth.permissions = ["automation.read", "automation.manage"];
});

describe("AutomationRules", () => {
  it("lists rules in priority order in words and moves one up", async () => {
    const fetchMock = stubFetch((url, init) => {
      if (url.endsWith("/automation/rules") && !init?.method)
        return json(200, [rule("r2", "Second", 2), rule("r1", "First", 1, { dry_run: true })]);
      if (url.endsWith("/rules/order")) return json(200, []);
      return undefined;
    });
    wrap(<AutomationRules />);

    const items = await screen.findAllByRole("listitem");
    expect(items[0]).toHaveTextContent("1. First");
    expect(items[0]).toHaveTextContent("Dry run");
    expect(items[1]).toHaveTextContent("2. Second");
    expect(await screen.findAllByText(/Move to Sales/)).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Move Second up" }));
    await waitFor(() =>
      expect(bodyOf(fetchMock, "PUT", "/rules/order")).toEqual({ rule_ids: ["r2", "r1"] }),
    );
  });

  it("moves a rule at once, before the server answers", async () => {
    let answer: (response: Response) => void = () => {};
    stubFetch((url, init) => {
      if (url.endsWith("/automation/rules") && !init?.method)
        return json(200, [rule("r1", "First", 1), rule("r2", "Second", 2)]);
      return undefined;
    });
    const fetchMock = vi.mocked(fetch);
    const original = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((url, init) =>
      String(url).endsWith("/rules/order")
        ? new Promise<Response>((resolve) => (answer = resolve))
        : original(url, init),
    );
    wrap(<AutomationRules />);
    await screen.findAllByRole("listitem");

    fireEvent.click(screen.getByRole("button", { name: "Move Second up" }));
    await waitFor(() => expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("Second"));
    answer(json(200, []));
  });

  it("turns a rule off at once and puts it back when someone else changed it", async () => {
    let answer: (response: Response) => void = () => {};
    stubFetch((url, init) => {
      if (url.endsWith("/automation/rules") && !init?.method)
        return json(200, [rule("r1", "First", 1, { version: 3 })]);
      return undefined;
    });
    const fetchMock = vi.mocked(fetch);
    const original = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((url, init) =>
      String(url).endsWith("/rules/r1") && init?.method === "PATCH"
        ? new Promise<Response>((resolve) => (answer = resolve))
        : original(url, init),
    );
    wrap(<AutomationRules />);

    const toggle = await screen.findByRole("switch", { name: "First on" });
    expect(toggle).toBeChecked();
    fireEvent.click(toggle);

    await waitFor(() => expect(screen.getByRole("switch", { name: "First on" })).not.toBeChecked());
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(bodyOf(fetchMock, "PATCH", "/rules/r1")).toEqual({ enabled: false, version: 3 });

    answer(json(409, { error: { code: "version_conflict", message: "Changed" } }));
    await waitFor(() => expect(screen.getByRole("switch", { name: "First on" })).toBeChecked());
    expect(screen.getByText("On")).toBeInTheDocument();
  });

  it("hides the change buttons from people who can only read", async () => {
    auth.permissions = ["automation.read"];
    stubFetch((url) =>
      url.endsWith("/automation/rules") ? json(200, [rule("r1", "First", 1)]) : undefined,
    );
    wrap(<AutomationRules />);

    expect(await screen.findByRole("listitem")).toHaveTextContent("1. First");
    expect(screen.queryByRole("button", { name: "More for First" })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "New rule" })).not.toBeInTheDocument();
  });

  it("refuses people without the automation permission", () => {
    auth.permissions = [];
    stubFetch(() => undefined);
    wrap(<AutomationRules />);
    expect(screen.getByRole("alert")).toHaveTextContent("You do not have access to automations");
  });

  it("tests a made-up message and says which rule would act", async () => {
    const fetchMock = stubFetch((url) => {
      if (url.endsWith("/automation/rules")) return json(200, [rule("r1", "Pricing", 1)]);
      if (url.endsWith("/automation/test"))
        return json(200, {
          matched_rule_id: "r1",
          actions: [{ type: "assign_team", team_id: "t1" }],
          dry_run_rule_ids: [],
          not_checked: [],
          rules: [
            {
              rule_id: "r1",
              name: "Pricing",
              priority: 1,
              listens: true,
              matched: true,
              dry_run: false,
              checks: [],
            },
          ],
        });
      return undefined;
    });
    wrap(<AutomationRules />);
    await screen.findByRole("listitem");

    fireEvent.change(screen.getByLabelText("Customer message"), { target: { value: "price?" } });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));

    expect(await screen.findByText("Pricing would act.")).toBeInTheDocument();
    expect(bodyOf(fetchMock, "POST", "/automation/test")).toMatchObject({
      trigger: "message_received",
      text: "price?",
      first_message: false,
    });
  });
});

describe("RuleEditor", () => {
  it("on a save with gaps, lists them, focuses the list and sends nothing", async () => {
    const fetchMock = stubFetch(() => undefined);
    wrap(<RuleEditor ruleId={null} />);

    fireEvent.click(await screen.findByRole("button", { name: "Save rule" }));

    const summary = await screen.findByRole("alert", { name: "Fix these to save the rule" });
    expect(summary).toHaveTextContent("Give the rule a name.");
    expect(summary).toHaveTextContent("Action 1 (Reply with text): write the reply.");
    await waitFor(() => expect(summary).toHaveFocus());
    expect(screen.getByLabelText("Name")).toHaveAttribute("aria-invalid", "true");
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);

    // Following a problem's link lands on the control to fix, and the list shrinks as it's fixed.
    fireEvent.click(screen.getByRole("link", { name: /write the reply/ }));
    expect(screen.getByLabelText("Reply")).toHaveFocus();
    fireEvent.change(screen.getByLabelText("Reply"), { target: { value: "Hi" } });
    expect(summary).not.toHaveTextContent("write the reply");
  });

  it("creates a new rule in dry run by default and goes back to the list", async () => {
    const fetchMock = stubFetch((url, init) =>
      url.endsWith("/automation/rules") && init?.method === "POST"
        ? json(201, rule("r9", "Hello", 1))
        : undefined,
    );
    wrap(<RuleEditor ruleId={null} />);

    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: " Hello " } });
    fireEvent.change(screen.getByLabelText("Reply"), {
      target: { value: "Thanks, we will reply soon." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/automations/"));
    expect(bodyOf(fetchMock, "POST", "/automation/rules")).toMatchObject({
      name: "Hello",
      trigger: "message_received",
      dry_run: true,
      enabled: true,
      cooldown_seconds: 600,
      definition: {
        conditions: [],
        actions: [{ type: "reply_text", text: "Thanks, we will reply soon." }],
      },
    });
  });

  it("builds When, If and Then from menus and keeps the action order", async () => {
    const fetchMock = stubFetch((url, init) =>
      url.endsWith("/automation/rules") && init?.method === "POST"
        ? json(201, rule("r9", "Welcome", 1))
        : undefined,
    );
    wrap(<RuleEditor ruleId={null} />);

    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Welcome" } });
    expect(screen.getByText("When a customer sends a message, do 1 thing.")).toBeInTheDocument();
    expect(screen.getByText(/acts on every message/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Add condition" }));
    fireEvent.click(
      await screen.findByRole("menuitem", { name: "First message from this customer" }),
    );
    expect(
      await screen.findByText(
        "When a customer sends a message and its condition holds, do 1 thing.",
      ),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Reply"), { target: { value: "Welcome!" } });
    fireEvent.click(screen.getByRole("button", { name: "Add action" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Add an internal note" }));
    fireEvent.change(await screen.findByLabelText("Note"), { target: { value: "New lead" } });
    fireEvent.click(screen.getByRole("button", { name: "Move up: Add an internal note" }));
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/automations/"));
    expect(bodyOf(fetchMock, "POST", "/automation/rules")).toMatchObject({
      definition: {
        conditions: [{ type: "first_message", value: true }],
        actions: [
          { type: "add_note", text: "New lead" },
          { type: "reply_text", text: "Welcome!" },
        ],
      },
    });
  });

  it("edits an existing rule with its version and without the trigger", async () => {
    const fetchMock = stubFetch((url, init) => {
      if (url.endsWith("/rules/r1") && !init?.method)
        return json(200, rule("r1", "Pricing", 1, { version: 4 }));
      if (url.endsWith("/rules/r1") && init?.method === "PATCH")
        return json(200, rule("r1", "Prices", 1));
      return undefined;
    });
    wrap(<RuleEditor ruleId="r1" />);

    const name = await screen.findByLabelText("Name");
    expect(name).toHaveValue("Pricing");
    fireEvent.change(name, { target: { value: "Prices" } });
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));

    await waitFor(() => expect(push).toHaveBeenCalled());
    const body = bodyOf(fetchMock, "PATCH", "/rules/r1");
    expect(body).toMatchObject({ name: "Prices", version: 4 });
    expect(body).not.toHaveProperty("trigger");
  });

  it("refuses people who can only read rules", () => {
    auth.permissions = ["automation.read"];
    stubFetch(() => undefined);
    wrap(<RuleEditor ruleId={null} />);
    expect(screen.getByRole("alert")).toHaveTextContent("changing automations");
  });
});

describe("ExecutionLog", () => {
  it("shows runs with reasons in words and filters by status", async () => {
    const run: Execution = {
      id: "e1",
      rule_id: "r1",
      rule_name: "Pricing",
      rule_version: 1,
      conversation_id: "c1",
      message_id: "m1",
      trigger: "message_received",
      status: "skipped",
      skip_reason: "manual_takeover",
      dry_run: false,
      started_at: "2026-12-17T10:00:00Z",
      finished_at: "2026-12-17T10:00:00Z",
      actions: [],
    };
    const fetchMock = stubFetch((url) =>
      url.includes("/automation/executions?")
        ? json(200, { items: [run], next_cursor: null })
        : undefined,
    );
    wrap(<ExecutionLog />);

    expect(await screen.findByText("Someone has taken this conversation over")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the conversation" })).toHaveAttribute(
      "href",
      expect.stringContaining("id=c1"),
    );

    fireEvent.change(screen.getByLabelText("Show"), { target: { value: "failed" } });
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/automation/executions?limit=50&status=failed"),
        expect.anything(),
      ),
    );
  });
});
