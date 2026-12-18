import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ConfirmProvider } from "@/components/ui/confirm";
import type { Job, Run } from "@/features/bulk/api";
import { JobEditor } from "@/features/bulk/job-editor";
import { BulkJobs } from "@/features/bulk/jobs";
import { RunMonitor } from "@/features/bulk/runs";

const auth = vi.hoisted(() => ({ permissions: ["bulk.manage", "bulk.reports.read"] }));
const push = vi.hoisted(() => vi.fn());

vi.mock("@/lib/auth/auth-provider", () => ({
  useAuth: () => ({
    organizationId: "org1",
    can: (permission: string) => auth.permissions.includes(permission),
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const connections = [
  {
    id: "c1",
    messaging_accounts: [
      {
        id: "acc1",
        phone_numbers: [
          {
            id: "p1",
            display_phone_number: "+92 300 0000000",
            verified_name: "Shop",
            messaging_account_id: "acc1",
            quality_rating: "GREEN",
            sending_paused: false,
          },
        ],
      },
    ],
  },
];

const templates = [
  {
    id: "t1",
    name: "order_update",
    language: "en_US",
    category: "UTILITY",
    status: "APPROVED",
    is_sendable: true,
    removed_at: null,
    messaging_account_id: "acc1",
    components: [{ type: "BODY", text: "Hello {{1}}, this is order_update." }],
  },
];

const job = (extra: Partial<Job> = {}): Job => ({
  id: "j1",
  name: "Eid sale",
  description: null,
  status: "active",
  revision: 2,
  latest_version: 1,
  definition: {
    schema_version: 1,
    phone_number_id: "p1",
    template_id: "t1",
    variables: [{ source: "contact_name", fallback: "there" }],
    audience: { all_contacts: true, tag_ids: [], contact_ids: [], exclude_tag_ids: [] },
    opt_in_policy: "opted_in_only",
  },
  cloned_from_job_id: null,
  last_run: null,
  archived_at: null,
  created_at: "2026-12-18T00:00:00Z",
  updated_at: "2026-12-18T00:00:00Z",
  ...extra,
});

const run = (extra: Partial<Run> = {}): Run => ({
  id: "r1",
  job_id: "j1",
  job_name: "Eid sale",
  job_version: 1,
  number: 1,
  status: "running",
  status_reason: null,
  phone_number_id: "p1",
  display_phone_number: "+92 300 0000000",
  template_id: "t1",
  template_name: "order_update",
  template_language: "en_US",
  template_body: "Hello {{1}}, this is order_update.",
  quality_baseline: "GREEN",
  scheduled_at: null,
  prepared_at: "2026-12-18T00:00:00Z",
  started_at: "2026-12-18T00:00:01Z",
  finished_at: null,
  total_recipients: 5,
  eligible_recipients: 4,
  exclusion_counts: { opted_out: 1 },
  progress: {
    pending: 2,
    submitted: 2,
    failed: 0,
    cancelled: 0,
    excluded: 1,
    delivery: { delivered: 1, accepted: 1 },
  },
  created_by_user_id: null,
  created_at: "2026-12-18T00:00:00Z",
  ...extra,
});

function stubFetch(routes: (url: string, init?: RequestInit) => Response | undefined) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    const answer = routes(url, init);
    if (answer) return Promise.resolve(answer);
    if (url.endsWith("/connections")) return Promise.resolve(json(200, connections));
    if (url.endsWith("/templates")) return Promise.resolve(json(200, templates));
    if (url.includes("/recipients"))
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

const callTo = (fetchMock: ReturnType<typeof vi.fn>, method: string, path: string) =>
  fetchMock.mock.calls.find(
    ([url, init]) =>
      String(url).includes(path) && (init as RequestInit | undefined)?.method === method,
  ) as [string, RequestInit] | undefined;

afterEach(() => {
  vi.unstubAllGlobals();
  push.mockReset();
  auth.permissions = ["bulk.manage", "bulk.reports.read"];
});

describe("BulkJobs", () => {
  it("checks the audience before sending, then starts one run", async () => {
    const fetchMock = stubFetch((url, init) => {
      if (url.endsWith("/bulk/jobs") && !init?.method) return json(200, [job()]);
      if (url.endsWith("/bulk/preview"))
        return json(200, {
          total: 5,
          eligible: 4,
          excluded: { opted_out: 1 },
          too_many: false,
          max_recipients: 50000,
          template_problem: null,
          sample: [],
          excluded_sample: [],
        });
      if (url.endsWith("/jobs/j1/runs")) return json(202, run({ status: "preparing" }));
      return undefined;
    });
    wrap(<BulkJobs />);

    expect(await screen.findByText("Eid sale")).toBeInTheDocument();
    expect(
      await screen.findByText(/order_update \(en_US\) from \+92 300 0000000/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(screen.queryByRole("button", { name: /Send to/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Check audience" }));

    expect(await screen.findByText(/4 of 5 contacts would get/)).toBeInTheDocument();
    expect(screen.getByText(/1 left out: Asked not to be messaged/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send to 4 contacts" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/bulk-messaging/run/?id=r1"));
    const [, init] = callTo(fetchMock, "POST", "/jobs/j1/runs")!;
    expect(JSON.parse(String(init.body))).toEqual({ expected_version: 1, scheduled_at: null });
    expect(new Headers(init.headers).get("Idempotency-Key")).toMatch(/^run-j1-/);
  });

  it("refuses people without the bulk permission", () => {
    auth.permissions = [];
    stubFetch(() => undefined);
    wrap(<BulkJobs />);
    expect(screen.getByRole("alert")).toHaveTextContent("You do not have access to bulk messaging");
  });
});

describe("JobEditor", () => {
  it("builds a definition from the chosen number, template and audience", async () => {
    const fetchMock = stubFetch((url, init) => {
      if (url.endsWith("/bulk/jobs") && init?.method === "POST") return json(201, job());
      if (url.endsWith("/bulk/preview"))
        return json(200, {
          total: 5,
          eligible: 4,
          excluded: { opted_out: 1 },
          too_many: false,
          max_recipients: 50000,
          template_problem: null,
          sample: [],
          excluded_sample: [],
        });
      return undefined;
    });
    wrap(<JobEditor jobId={null} />);

    const steps = screen.getByRole("navigation", { name: "Job steps" });
    const current = () => steps.querySelector('[aria-current="step"]')?.textContent;

    // Each step checks its own fields before moving on.
    fireEvent.click(screen.getByRole("button", { name: "Next: Message" }));
    expect(await screen.findByText("Give the job a name.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Eid sale" } });
    fireEvent.click(screen.getByRole("button", { name: "Next: Message" }));
    expect(current()).toContain("Message");

    fireEvent.click(screen.getByRole("button", { name: "Next: Audience" }));
    expect(await screen.findByText("Pick the number to send from.")).toBeInTheDocument();
    await screen.findByRole("option", { name: /\+92 300 0000000/ });
    fireEvent.change(screen.getByLabelText("Send from"), { target: { value: "p1" } });
    await screen.findByRole("option", { name: /order_update/ });
    fireEvent.change(screen.getByLabelText("Template"), { target: { value: "t1" } });
    expect(screen.getByText("Variable 1")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("If empty, use"), { target: { value: "friend" } });
    fireEvent.click(screen.getByRole("button", { name: "Next: Audience" }));

    expect(screen.getByLabelText("Who to send to")).toHaveValue("all");
    fireEvent.click(screen.getByRole("button", { name: "Next: Review" }));

    // The review checks the audience by itself and sums up the choices.
    expect(await screen.findByText(/4 of 5 contacts would get/)).toBeInTheDocument();
    expect(screen.getByText("All contacts")).toBeInTheDocument();
    // Going back through the steps keeps what was typed.
    fireEvent.click(within(steps).getByRole("button", { name: /Details/ }));
    expect(screen.getByLabelText("Name")).toHaveValue("Eid sale");
    fireEvent.click(within(steps).getByRole("button", { name: /Review/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save as draft" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/bulk-messaging/"));
    const [, init] = callTo(fetchMock, "POST", "/bulk/jobs")!;
    expect(JSON.parse(String(init.body))).toEqual({
      name: "Eid sale",
      description: null,
      definition: {
        schema_version: 1,
        phone_number_id: "p1",
        template_id: "t1",
        variables: [{ source: "contact_name", fallback: "friend" }],
        audience: { all_contacts: true, tag_ids: [], contact_ids: [], exclude_tag_ids: [] },
        opt_in_policy: "opted_in_only",
      },
    });
  });
});

describe("RunMonitor", () => {
  it("shows progress and pauses the run", async () => {
    let status: Run["status"] = "running";
    const fetchMock = stubFetch((url, init) => {
      if (url.endsWith("/runs/r1/pause") && init?.method === "POST") {
        status = "pause_requested";
        return json(200, run({ status }));
      }
      if (url.endsWith("/runs/r1")) return json(200, run({ status }));
      return undefined;
    });
    wrap(<RunMonitor runId="r1" />);

    expect(await screen.findByText("Eid sale, run #1")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Run progress" })).toHaveAttribute(
      "aria-valuenow",
      "50",
    );
    expect(screen.getByText(/1: Asked not to be messaged/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(await screen.findByText("Pausing after the current batch.")).toBeInTheDocument();
    expect(callTo(fetchMock, "POST", "/runs/r1/pause")).toBeDefined();
    expect(screen.getByText("Pausing")).toBeInTheDocument();
  });

  it("explains an automatic pause and hides controls from report readers", async () => {
    auth.permissions = ["bulk.reports.read"];
    stubFetch((url) =>
      url.endsWith("/runs/r1")
        ? json(200, run({ status: "paused", status_reason: "quality_dropped" }))
        : undefined,
    );
    wrap(<RunMonitor runId="r1" />);

    expect(await screen.findByText(/quality rating dropped/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Resume" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel run" })).not.toBeInTheDocument();
  });
});
