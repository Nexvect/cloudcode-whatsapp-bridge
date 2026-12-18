/**
 * Takes screenshots of the dashboard with made-up data, in the light and the dark theme.
 *
 *   pnpm build                      # makes out/
 *   node scripts/ui-screenshots.mjs [output folder]
 *
 * Needs the `playwright` package and its Chromium (`npx playwright install chromium`). No
 * backend: every /api/v1 call is answered here, so the shots look the same every time.
 */
import { createReadStream, existsSync, mkdirSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, join, resolve } from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const ROOT = resolve(import.meta.dirname, "..");
const OUT_DIR = join(ROOT, "out");
const SHOTS = resolve(process.argv[2] ?? join(ROOT, "ui-screenshots"));
const PORT = 4777;
const ORG = "org1";

if (!existsSync(OUT_DIR)) {
  console.error("No out/ folder. Run `pnpm build` first.");
  process.exit(1);
}
mkdirSync(SHOTS, { recursive: true });

// ---------------------------------------------------------------- static server for out/

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".txt": "text/plain",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
  ".png": "image/png",
};

function fileFor(pathname) {
  const clean = decodeURIComponent(pathname).replace(/\.\.+/g, "");
  for (const candidate of [clean, join(clean, "index.html"), `${clean}.html`]) {
    const full = join(OUT_DIR, candidate);
    if (existsSync(full) && statSync(full).isFile()) return full;
  }
  return join(OUT_DIR, "404.html");
}

const server = createServer((request, response) => {
  const file = fileFor(new URL(request.url, "http://x").pathname);
  response.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" });
  createReadStream(file).pipe(response);
});
await new Promise((done) => server.listen(PORT, "127.0.0.1", done));
const BASE = `http://127.0.0.1:${PORT}`;

// ---------------------------------------------------------------- made-up data

const now = Date.now();
const ago = (minutes) => new Date(now - minutes * 60_000).toISOString();
const day = (offset) => new Date(now - offset * 86_400_000).toISOString().slice(0, 10);
const page = (items) => ({ items, next_cursor: null });

const schema = readFileSync(join(ROOT, "src/lib/api/schema.gen.ts"), "utf8");
const PERMISSIONS = [
  ...(schema.match(/Permission: ([^;]+);/)?.[1].matchAll(/"([^"]+)"/g) ?? []),
].map((match) => match[1]);

const me = {
  user: {
    id: "u1",
    email: "basil@example.com",
    full_name: "Basil",
    status: "active",
    mfa_enabled: true,
  },
  platform_roles: [],
  platform_permissions: [],
  memberships: [
    {
      organization_id: ORG,
      organization_name: "Acme Traders",
      organization_slug: "acme",
      permissions: PERMISSIONS,
      role: "owner",
    },
  ],
};

const phone = {
  id: "p1",
  display_phone_number: "+92 300 1112233",
  verified_name: "Acme Traders",
  messaging_account_id: "acc1",
  meta_phone_number_id: "1001",
  quality_rating: "GREEN",
  sending_paused: false,
  status: "active",
  meta_status: "CONNECTED",
  messaging_limit_tier: "TIER_1K",
  max_messages_per_second: 80,
  platform_type: "CLOUD_API",
  is_coexistence: false,
  coexistence_sync_state: "not_applicable",
  coexistence_sync_deadline_at: null,
  synced_at: ago(30),
};
const connections = [
  {
    id: "cn1",
    mode: "embedded_signup",
    state: "active",
    is_working: true,
    next_action: "none",
    granted_scopes: [],
    activated_at: ago(60 * 24 * 20),
    created_at: ago(60 * 24 * 20),
    disconnected_at: null,
    state_changed_at: ago(60 * 24 * 20),
    token_expires_at: null,
    token_last_validated_at: ago(30),
    last_error_code: null,
    last_error_message: null,
    messaging_accounts: [
      { id: "acc1", name: "Acme Traders", waba_id: "2001", phone_numbers: [phone] },
    ],
  },
];

const templates = [
  {
    id: "tp1",
    name: "order_update",
    language: "en_US",
    category: "UTILITY",
    status: "APPROVED",
    is_sendable: true,
    removed_at: null,
    messaging_account_id: "acc1",
    components: [
      {
        type: "BODY",
        text: "Hi {{1}}, your order {{2}} is on its way. Reply here with any question.",
      },
    ],
  },
  {
    id: "tp2",
    name: "eid_offer",
    language: "en_US",
    category: "MARKETING",
    status: "APPROVED",
    is_sendable: true,
    removed_at: null,
    messaging_account_id: "acc1",
    components: [
      { type: "BODY", text: "Eid Mubarak {{1}}! Take 20% off everything until Sunday." },
    ],
  },
];

const tags = [
  { id: "t1", name: "VIP", color: "#d97706" },
  { id: "t2", name: "Wholesale", color: "#2563eb" },
  { id: "t3", name: "Lahore", color: "#16a34a" },
  { id: "t4", name: "New lead", color: "#9333ea" },
];
const tag = (id) => tags.find((t) => t.id === id);

const people = [
  ["Ali Khan", "+923001234567", ["t1", "t3"]],
  ["Ayesha Siddiqui", "+923214455667", ["t2"]],
  ["Hamza Malik", "+923335566778", ["t4"]],
  ["Fatima Noor", "+923451239876", ["t1"]],
  ["Usman Tariq", "+923008887766", []],
  ["Zainab Riaz", "+923124567890", ["t3", "t4"]],
  ["Bilal Ahmed", "+923339998877", ["t2", "t3"]],
  ["Sana Javed", "+923017654321", []],
];
const contacts = people.map(([name, number, tagIds], index) => ({
  id: `k${index + 1}`,
  display_name: name,
  email: index % 3 === 0 ? `${name.split(" ")[0].toLowerCase()}@example.com` : null,
  status: "active",
  primary_phone: number,
  tags: tagIds.map(tag),
  consent: index === 4 ? "unknown" : "opted_in",
  created_at: ago(60 * 24 * (index + 3)),
  updated_at: ago(60 * (index + 1)),
  last_message_at: ago(15 * (index + 1)),
}));

const previews = [
  ["Is the blue kurta available in medium?", 2, null, "Support"],
  ["Thanks! Got the parcel today", 0, "Basil", "Support"],
  ["Can you send the wholesale price list?", 1, "Sara Ali", "Sales"],
  ["What time do you close on Friday?", 0, null, "Support"],
  ["Order #4417 still says pending", 3, null, "Support"],
  ["Ok, I will pay on delivery", 0, "Basil", "Sales"],
];
const conversations = previews.map(([text, unread, assignee, team], index) => ({
  id: `c${index + 1}`,
  phone_number_id: "p1",
  contact_id: contacts[index].id,
  customer: {
    identity_id: `i${index + 1}`,
    contact_id: contacts[index].id,
    identifier_type: "phone",
    identifier_value: contacts[index].primary_phone,
    profile_name: contacts[index].display_name,
  },
  status: index === 3 ? "pending" : "open",
  automation_state: "idle",
  automation_paused_at: null,
  team_id: team === "Sales" ? "tm2" : "tm1",
  team_name: team,
  assignee_user_id: assignee === "Basil" ? "u1" : assignee ? "u2" : null,
  assignee_name: assignee,
  assigned_at: assignee ? ago(90) : null,
  last_inbound_at: ago(4 + index * 17),
  last_outbound_at: ago(20 + index * 17),
  last_message_at: ago(4 + index * 17),
  last_message_preview: text,
  unread_count: unread,
  window_expires_at: new Date(now + 20 * 3_600_000).toISOString(),
  window_open: true,
}));

let messageId = 0;
const message = (direction, body, minutes, extra = {}) => ({
  id: `m${++messageId}`,
  conversation_id: "c1",
  direction,
  source: direction === "inbound" ? "customer" : "agent",
  message_type: "text",
  content: { body },
  occurred_at: ago(minutes),
  sent_at: direction === "outbound" ? ago(minutes) : null,
  delivered_at: direction === "outbound" ? ago(minutes) : null,
  read_at: direction === "outbound" ? ago(minutes - 1) : null,
  failed_at: null,
  processing_state: direction === "outbound" ? "sent" : null,
  provider_status: direction === "outbound" ? "read" : null,
  attempt_count: 1,
  created_by_user_id: direction === "outbound" ? "u1" : null,
  last_error_code: null,
  reply_to_wamid: null,
  wamid: `wamid.${messageId}`,
  ...extra,
});
const thread = [
  message(
    "inbound",
    "Assalam o alaikum! Do you still have the blue kurta from your Instagram post?",
    60 * 26,
  ),
  message(
    "outbound",
    "Walaikum assalam Ali! Yes, it is in stock in small, medium and large.",
    60 * 26 - 3,
  ),
  message("inbound", "Great. What is the price with delivery to Lahore?", 60 * 26 - 5),
  message("outbound", "It is Rs 3,450 and delivery to Lahore is free this week.", 60 * 26 - 7),
  message("inbound", "Perfect, I will think about it and come back", 60 * 26 - 9),
  message("inbound", "Hi again 👋", 9),
  message("inbound", "Is the blue kurta available in medium?", 4),
].reverse();

const members = [
  ["u1", "Basil", "basil@example.com", "owner", "active", true],
  ["u2", "Sara Ali", "sara@example.com", "admin", "active", true],
  ["u3", "Omar Farooq", "omar@example.com", "agent", "active", false],
  ["u4", "Hina Shah", "hina@example.com", "agent", "invited", false],
].map(([user_id, full_name, email, role, status, mfa_enabled], index) => ({
  membership_id: `mb${index + 1}`,
  user_id,
  full_name,
  email,
  role,
  status,
  mfa_enabled,
  invited_at: ago(60 * 24 * 30),
  accepted_at: status === "active" ? ago(60 * 24 * 29) : null,
}));
const teams = [
  { id: "tm1", name: "Support", description: null, is_default: true, status: "active" },
  { id: "tm2", name: "Sales", description: null, is_default: false, status: "active" },
].map((team) => ({ ...team, created_at: ago(60 * 24 * 30), updated_at: ago(60 * 24 * 30) }));

const rule = (id, priority, name, trigger, conditions, actions, extra = {}) => ({
  id,
  priority,
  name,
  description: null,
  trigger,
  status: "active",
  dry_run: false,
  cooldown_seconds: 600,
  no_reply_minutes: trigger === "no_reply" ? 30 : null,
  phone_number_ids: [],
  version: 3,
  definition: { schema_version: 1, conditions, actions },
  created_at: ago(60 * 24 * 10),
  updated_at: ago(60 * 24 * 2),
  created_by_user_id: "u1",
  updated_by_user_id: "u1",
  ...extra,
});
const rules = [
  rule(
    "r1",
    1,
    "Price questions",
    "message_received",
    [
      {
        type: "keywords",
        keywords: ["price", "rate", "kitna"],
        mode: "contains",
        case_sensitive: false,
      },
    ],
    [
      { type: "reply_text", text: "Thanks for asking! Our price list is here: acme.pk/prices" },
      { type: "add_tags", tag_ids: ["t4"] },
    ],
  ),
  rule(
    "r2",
    2,
    "After hours reply",
    "message_received",
    [
      {
        type: "business_hours",
        inside: false,
        timezone: "Asia/Karachi",
        days: ["mon", "tue", "wed", "thu", "fri", "sat"],
        start: "10:00",
        end: "20:00",
      },
    ],
    [{ type: "reply_text", text: "We are closed now and will reply at 10 AM." }],
  ),
  rule(
    "r3",
    3,
    "Wholesale to Sales",
    "conversation_opened",
    [{ type: "contact_tags", tag_ids: ["t2"], mode: "any" }],
    [{ type: "assign_team", team_id: "tm2" }],
  ),
  rule(
    "r4",
    4,
    "Nudge after 30 minutes",
    "no_reply",
    [],
    [{ type: "notify", message: "A customer is waiting", user_ids: [], team_ids: ["tm1"] }],
    { dry_run: true },
  ),
];

const runSummary = (id, number, status, total, minutes) => ({
  id,
  job_id: "j1",
  job_name: "Eid sale",
  job_version: 1,
  number,
  status,
  status_reason: null,
  total_recipients: total,
  eligible_recipients: total - 12,
  created_at: ago(minutes),
  scheduled_at: null,
  started_at: ago(minutes - 1),
  finished_at: status === "completed" ? ago(minutes - 40) : null,
});
const job = (id, name, template, extra = {}) => ({
  id,
  name,
  description: null,
  status: "active",
  revision: 2,
  latest_version: 2,
  definition: {
    schema_version: 1,
    phone_number_id: "p1",
    template_id: template,
    variables: [{ source: "contact_name", fallback: "there" }],
    audience: { all_contacts: false, tag_ids: ["t1"], contact_ids: [], exclude_tag_ids: [] },
    opt_in_policy: "opted_in_only",
  },
  cloned_from_job_id: null,
  last_run: null,
  archived_at: null,
  created_at: ago(60 * 24 * 6),
  updated_at: ago(60 * 24 * 2),
  ...extra,
});
const jobs = [
  job("j1", "Eid sale", "tp2", { last_run: runSummary("run1", 3, "running", 1240, 25) }),
  job("j2", "Order shipped", "tp1", { last_run: runSummary("run2", 12, "completed", 86, 60 * 5) }),
  job("j3", "VIP early access", "tp2", { status: "draft" }),
];

const days = Array.from({ length: 14 }, (_, index) => {
  const wave = Math.sin(index / 2) * 8;
  return {
    day: day(13 - index),
    opened: Math.round(12 + wave + (index % 3)),
    resolved: Math.round(10 + wave),
    inbound_messages: Math.round(90 + wave * 6 + index * 3),
    outbound_messages: Math.round(70 + wave * 5 + index * 2),
  };
});
const sum = (key) => days.reduce((total, row) => total + row[key], 0);
const inboxReport = {
  period: { first_day: days[0].day, last_day: days.at(-1).day, timezone: "Asia/Karachi" },
  opened: sum("opened"),
  resolved: sum("resolved"),
  reopened: 6,
  inbound_messages: sum("inbound_messages"),
  outbound_messages: sum("outbound_messages"),
  first_response: { median_seconds: 154, average_seconds: 260, count: 140 },
  resolution: { median_seconds: 5400, average_seconds: 9000, count: 130 },
  days,
};

const notice = (id, kind, title, body, minutes, read) => ({
  id,
  kind,
  title,
  body,
  link: kind === "conversation.assigned" ? "/inbox/?id=c1" : null,
  entity_id: null,
  entity_type: null,
  created_at: ago(minutes),
  read_at: read ? ago(Math.max(0, minutes - 1)) : null,
});

const baseNotifications = () => [
  notice("n1", "conversation.assigned", "Ali Khan was assigned to you", "Is the blue kurta available in medium?", 5, false),
  notice("n2", "automation.notify", "Price questions rule needs you", "A customer asked for a discount the rule can't answer.", 25, false),
  notice("n3", "bulk.run_auto_paused", "Eid sale run #3 paused", "Too many numbers failed in a row, so the send paused itself.", 70, true),
  notice("n4", "connection.needs_attention", "WhatsApp number needs attention", "Meta asked to verify the business display name.", 60 * 26, true),
];
let notifications = baseNotifications();
let unreadCount = 2;

// ---------------------------------------------------------------- the fake API

function answer(path, method, inboxPreviousPeriod) {
  const org = `/api/v1/organizations/${ORG}`;
  if (path === "/api/v1/auth/refresh") return { access_token: "screenshot", expires_in: 900 };
  if (path === "/api/v1/me") return me;
  if (path.startsWith("/health"))
    return { status: "ok", checks: { database: "ok", redis: "ok", worker: "ok" } };
  if (path === org) {
    return {
      id: ORG,
      name: "Acme Traders",
      slug: "acme",
      status: "active",
      timezone: "Asia/Karachi",
      created_at: ago(60 * 24 * 40),
      updated_at: ago(60 * 24 * 2),
    };
  }
  if (method !== "GET") return {};
  const rest = path.slice(org.length);
  if (rest === "/conversations") return page(conversations);
  const conversation = rest.match(/^\/conversations\/(c\d+)$/);
  if (conversation) return conversations.find((c) => c.id === conversation[1]);
  if (/^\/conversations\/c\d+\/messages$/.test(rest)) return page(thread);
  if (/^\/conversations\/c\d+\/(notes|events)$/.test(rest)) return page([]);
  if (rest === "/inbox/stream-tickets") return null;
  if (rest === "/teams") return teams;
  if (/^\/teams\/[^/]+\/members$/.test(rest)) {
    return members
      .slice(0, 3)
      .map((member) => ({
        user_id: member.user_id,
        full_name: member.full_name,
        email: member.email,
        role: "member",
        added_at: ago(60 * 24 * 9),
      }));
  }
  if (rest === "/users") return page(members);
  if (rest === "/whatsapp/connections" || rest === "/connections") return connections;
  if (rest === "/whatsapp/templates" || rest === "/templates") return templates;
  if (rest === "/contacts") return page(contacts);
  if (/^\/contacts\/k\d+$/.test(rest)) return contacts[0];
  if (rest === "/contact-tags") return tags;
  if (rest === "/contact-fields") {
    return [{ id: "f1", key: "city", label: "City", field_type: "text", archived_at: null }];
  }
  if (
    rest === "/contact-imports" ||
    rest === "/contact-exports" ||
    rest === "/contact-duplicates"
  ) {
    return rest === "/contact-duplicates" ? [] : page([]);
  }
  if (rest === "/automation/rules") return rules;
  const oneRule = rest.match(/^\/automation\/rules\/(r\d+)$/);
  if (oneRule) return rules.find((r) => r.id === oneRule[1]);
  if (rest === "/bulk/jobs") return jobs;
  if (/^\/bulk\/jobs\/j\d+\/versions$/.test(rest)) return [];
  const oneJob = rest.match(/^\/bulk\/jobs\/(j\d+)$/);
  if (oneJob) return jobs.find((j) => j.id === oneJob[1]);
  if (rest === "/bulk/runs") return page(jobs.filter((j) => j.last_run).map((j) => j.last_run));
  if (rest === "/reports/inbox") {
    if (!inboxPreviousPeriod) return inboxReport;
    const scale = (n) => Math.round(n * 0.82);
    return {
      ...inboxReport,
      opened: scale(inboxReport.opened),
      resolved: scale(inboxReport.resolved),
      inbound_messages: scale(inboxReport.inbound_messages),
      outbound_messages: scale(inboxReport.outbound_messages),
      first_response: { median_seconds: 210, average_seconds: 330, count: 110 },
      resolution: { median_seconds: 6600, average_seconds: 9800, count: 100 },
    };
  }
  if (rest === "/reports/bulk") {
    return {
      period: inboxReport.period,
      truncated: false,
      totals_by_state: { sent: 1180, failed: 14 },
      totals_by_delivery: { delivered: 1120, read: 840 },
      runs: [
        {
          run_id: "run1",
          job_id: "j1",
          job_name: "Eid sale",
          number: 3,
          status: "running",
          total_recipients: 1240,
          eligible_recipients: 1228,
          created_at: ago(25),
          finished_at: null,
          by_state: { sent: 980, failed: 9 },
          by_delivery: { delivered: 930, read: 610 },
        },
        {
          run_id: "run2",
          job_id: "j2",
          job_name: "Order shipped",
          number: 12,
          status: "completed",
          total_recipients: 86,
          eligible_recipients: 86,
          created_at: ago(300),
          finished_at: ago(290),
          by_state: { sent: 86 },
          by_delivery: { delivered: 84, read: 77 },
        },
      ],
    };
  }
  if (rest === "/reports/automation") {
    return {
      period: inboxReport.period,
      executions: 412,
      by_status: { succeeded: 398, failed: 3, skipped: 11 },
      rules: rules.map((r, index) => ({
        rule_id: r.id,
        rule_name: r.name,
        executions: [210, 120, 60, 22][index],
        by_status: { succeeded: [205, 118, 60, 15][index] },
        failed_actions: index === 0 ? 3 : 0,
      })),
      failures: [{ action_type: "reply_text", error_code: "WINDOW_CLOSED", count: 3 }],
    };
  }
  if (rest === "/notifications") return page(notifications);
  if (rest.startsWith("/notifications?")) return page(notifications);
  if (rest === "/notifications/unread-count") return { unread: unreadCount };
  if (rest === "/notifications/preferences") return [];
  if (/(\/|^)(audit|grants|support-access)/.test(rest)) return page([]);
  return [];
}

// ---------------------------------------------------------------- browser

const browser = await chromium.launch();
const problems = [];

async function newPage(theme, { signedIn = true, width = 1440, height = 900 } = {}) {
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: 2,
    colorScheme: theme,
    timezoneId: "Asia/Karachi",
    locale: "en-GB",
  });
  if (signedIn) {
    await context.addCookies([{ name: "cc_csrf", value: "screenshot", url: BASE }]);
  }
  await context.addInitScript(
    ([themeName, org]) => {
      localStorage.setItem("cc-theme", themeName);
      localStorage.setItem("cc.currentOrganizationId", org);
    },
    [theme, ORG],
  );
  await context.route(/\/(api\/v1|health)\//, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/api/v1/auth/refresh" && !signedIn) {
      return route.fulfill({
        status: 401,
        json: {
          error: { code: "SESSION_INVALID", message: "No session", details: {}, request_id: null },
        },
      });
    }
    const today = new Date().toISOString().slice(0, 10);
    const previous =
      url.pathname.endsWith("/reports/inbox") &&
      (url.searchParams.get("last_day") ?? today) < days.at(-1).day;
    const body = answer(url.pathname, request.method(), previous);
    if (body === null || body === undefined) {
      return route.fulfill({
        status: 404,
        json: { error: { code: "NOT_FOUND", message: "Not here", details: {}, request_id: null } },
      });
    }
    return route.fulfill({ status: 200, json: body });
  });
  const tab = await context.newPage();
  tab.on("pageerror", (error) => problems.push(`${theme} ${tab.url()}: ${error.message}`));
  return tab;
}

async function shoot(tab, name, waitFor) {
  try {
    if (waitFor)
      await tab.getByText(waitFor, { exact: false }).first().waitFor({ timeout: 15_000 });
  } catch {
    problems.push(`${name}: "${waitFor}" never showed`);
  }
  await tab.waitForLoadState("networkidle").catch(() => {});
  await tab.waitForTimeout(600);
  await tab.screenshot({ path: join(SHOTS, `${name}.png`) });
  console.log(`saved ${name}.png`);
}

const BELL_AREA = { x: 1440 - 460, y: 0, width: 460, height: 64 };

for (const theme of ["light", "dark"]) {
  notifications = baseNotifications();
  unreadCount = 2;

  const tab = await newPage(theme);
  // The live stream: "ready" only, until a notification arrives; then also a hint, the same
  // one the server sends. Each response ends, so the browser reconnects about once a second.
  let arrived = false;
  await tab.route("**/inbox/stream-tickets", (route) =>
    route.fulfill({ status: 201, json: { ticket: "screenshot", expires_in: 30 } }),
  );
  await tab.route("**/inbox/stream?**", (route) => {
    const hint = JSON.stringify({ id: "h1", type: "notification.created", entity_id: "n0", ts: new Date().toISOString() });
    const body = "event: ready\ndata: {}\n\n" + (arrived ? `event: hint\ndata: ${hint}\n\n` : "");
    return route.fulfill({ status: 200, headers: { "content-type": "text/event-stream" }, body });
  });
  await tab.goto(`${BASE}/`);
  await shoot(tab, `01-bell-closed-${theme}`, "Welcome");
  await tab.screenshot({ path: join(SHOTS, `01-bell-closed-zoom-${theme}.png`), clip: BELL_AREA });

  const bell = tab.getByRole("button", { name: /^Notifications/ });
  await bell.click();
  await shoot(tab, `02-bell-open-${theme}`, "Mark all read");
  await tab.getByRole("button", { name: "Unread", exact: true }).click();
  await shoot(tab, `03-bell-open-unread-${theme}`, "Price questions");
  await tab.keyboard.press("Escape");
  await tab.waitForTimeout(400);

  // A new notification arrives: the count goes up and the bell refetches when the tab
  // becomes visible again (the same refetch a live hint triggers).
  notifications = [
    notice("n0", "conversation.assigned", "Ayesha Malik was assigned to you", "Can I change the delivery address?", 0, false),
    ...notifications,
  ];
  unreadCount = 3;
  arrived = true;
  await tab.getByRole("button", { name: "Notifications, 3 unread" }).waitFor({ timeout: 40_000 }).catch(() => problems.push("bell never went to 3"));
  await tab.waitForTimeout(110);
  await tab.screenshot({ path: join(SHOTS, `04-arriving-zoom-${theme}.png`), clip: BELL_AREA });
  console.log(`saved 04-arriving-zoom-${theme}.png`);
  await tab.waitForTimeout(800);
  await bell.click();
  await tab.waitForTimeout(120);
  await tab.screenshot({ path: join(SHOTS, `05-arriving-open-${theme}.png`) });
  console.log(`saved 05-arriving-open-${theme}.png`);
  await tab.waitForTimeout(600);
  await shoot(tab, `06-arrived-open-${theme}`, "Ayesha Malik");
  await tab.context().close();

  notifications = baseNotifications();
  unreadCount = 2;
  const phone = await newPage(theme, { width: 390, height: 844 });
  await phone.goto(`${BASE}/`);
  await phone.getByText("Welcome").first().waitFor({ timeout: 15_000 }).catch(() => {});
  await phone.getByRole("button", { name: /^Notifications/ }).click();
  await shoot(phone, `07-bell-open-phone-${theme}`, "Mark all read");
  await phone.context().close();
}

await browser.close();
server.close();
if (problems.length) {
  console.log("\nThings to look at:");
  for (const problem of problems) console.log(`- ${problem}`);
}
