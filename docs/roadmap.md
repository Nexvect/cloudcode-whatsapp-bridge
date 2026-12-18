# Delivery roadmap: 10 phases

The phases follow the spec's dependency order (§27, Work Packages 1–10). Each phase ends with
**working, tested, deployable software**. No phase leaves half-built features behind.

```
 Phase:  1 ─▶ 2 ─▶ 3 ─▶ 4 ─┬─▶ 6 ─▶ 7 ─┐
                           │           ├─▶ 9 ─▶ 10
                      5 ───┴─▶ 8 ──────┘
 (5 needs only 2; it can run in parallel with 3–4)

 Track 0 (non-code, start NOW, runs alongside everything): Meta readiness
```

| # | Phase | Spec | Main result | Status |
| --- | --- | --- | --- | --- |
| 1 | Foundation | WP1 | Repo, architecture, outbox, tenancy, CI, Docker | ✅ Done |
| 2 | Identity, RBAC, teams, audit | WP2, §19, §23.4 | Real users sign in; permissions enforced; audit trail | ✅ Done |
| 3 | Meta integration & onboarding | WP3, §6–8 | Customers connect WhatsApp via Embedded Signup | ✅ Done |
| 4 | Webhooks & Messaging Service | WP4, §9–10, §16 | Send/receive messages reliably | ✅ Done |
| 5 | Contacts & CSV | WP5, §14–15 | Contact database, import/export | ✅ Done |
| 6 | Inbox & real-time | WP6, §11, §17.3 | Team inbox with live updates | ✅ Done |
| 7 | Automation engine | WP7, §12 | Rules: first match, no loops, takeover-aware | ✅ Done |
| 8 | Bulk Messaging | WP8, §13 | Saved, reusable, safe bulk campaigns | ✅ Done |
| 9 | Reports, notifications, platform ops | WP9, §17–18, §24 | Reports, notification centre, kill switches, DLQ replay | ✅ Done |
| 10 | Hardening & launch | WP10, §26, §28 | Load/security tests, drills, UAT, go-live | 🟡 Code done; staging and owner items open |

### Track 0: Meta readiness (spec WP0). Start immediately, it is not code.

Meta approvals take **weeks** and are outside our control. They block real use of Phases 3–4.

- Confirm who legally owns the Meta Business Portfolio; set up two admins.
- Create the Meta Developer App and add the WhatsApp use case. Publish the privacy policy,
  terms, data-deletion URL and app domains.
- Configure Facebook Login for Business and an **Embedded Signup v5 configuration** (gives `config_id`).
- Start **Tech Provider** verification and business verification.
- Prepare App Review: a written justification per permission (`whatsapp_business_management`,
  `whatsapp_business_messaging`, `business_management` only if needed) and a screen recording per permission.
- Create test business assets and test phone numbers.
- **Exit:** app IDs/config IDs available as deployment config; review status documented.

---

## Phase 1: Foundation ✅

**Goal:** a codebase where doing the right thing is the easy thing.

Delivered: modular monolith with CI-enforced layers; FastAPI app factory; Celery with named
queues; transactional outbox + relay + idempotent consumers; API idempotency keys; tenant
isolation (repository filter + Postgres RLS); UUIDv7; structured logs with redaction and
request IDs; one error shape; security headers; health checks; Alembic; Next.js static shell
with generated API types; Docker dev + single-server prod (Caddy); backups; CI workflows; ADRs.

**Exit criteria (met):** setup works from README; checks green; containers start; migrations
and health checks pass.

---

## Phase 2: Identity, organizations, RBAC, teams, audit ✅

**Goal:** real people sign in, see only their organization, and can only do what their role
allows. Every sensitive change leaves an audit record.

### Data (new tables)

| Table | Purpose | Tenant-scoped (RLS) |
| --- | --- | --- |
| `users` | email (unique, lowercased), Argon2id hash, name, status, MFA state, encrypted TOTP secret | No (a user can belong to several orgs) |
| `platform_role_assignments` | PLATFORM_SUPER_ADMIN / PLATFORM_ADMIN_SUPPORT, separate from client roles | No |
| `organization_memberships` | user ↔ org, role (CLIENT_ADMIN / CLIENT_MANAGER / AGENT), state (invited/active/deactivated), invited/accepted timestamps | Yes |
| `teams` | name, default flag, status (active/archived) | Yes |
| `team_memberships` | team ↔ user, role (member/manager) | Yes |
| `auth_sessions` | **hashed** refresh token, family id, rotation counter, expiry, revoked_at, IP/user-agent | No |
| `auth_tokens` | single-use hashed tokens for password reset and invitations, expiry, used_at | No |
| `mfa_recovery_codes` | hashed one-time recovery codes | No |
| `audit_events` | append-only; org nullable for platform events; actor, action, entity, before/after summary, IP, user agent | RLS (nullable org) |

Permissions are a **code-level catalogue** (stable keys such as `users.manage`, `teams.manage`,
`inbox.handle`) mapped to roles in one module (`identity/permissions.py`). This is versioned
with the code, tested, and listed by `/me`. The spec's `permissions`/`role_permissions` tables
are deferred until per-customer custom roles are needed; ADR 0008 explains why.

### Authentication design (ADR 0008)

```
login(email, password) ──▶ [MFA enabled?] ──yes──▶ mfa_token (5 min) ──▶ /auth/mfa/verify(code)
                                   │no                                          │
                                   ▼                                            ▼
          access token (JWT, 15 min, in memory)  +  refresh token (opaque, 30 days,
          HttpOnly Secure SameSite=Strict cookie, path /api/v1/auth, hashed in DB)

/auth/refresh: rotate. The old token is marked used and a new one issued. If an ALREADY-USED
token comes back, it was stolen: revoke the whole session family.
```

- Argon2id (`argon2-cffi`) with automatic rehash when parameters change; constant-time
  behaviour for unknown emails (dummy hash) to prevent user enumeration.
- CSRF: the refresh cookie is `SameSite=Strict` and refresh/logout also require the
  `X-CSRF-Token` header to equal a non-HttpOnly `csrf_token` cookie (double submit).
  API calls use `Authorization: Bearer`, which browsers never attach automatically.
- Rate limits (Redis fixed window): login per IP+email, forgot-password, MFA verify.
- Password reset: single-use, 30-minute token, hashed at rest; success revokes all sessions.
  `forgot-password` always answers 202 (no "email not found" leak). Email goes through an
  outbox event → notification task (log/email adapter; Mailpit in dev).
- MFA: TOTP (`pyotp`) with the secret encrypted at rest (Fernet key from settings) + 10
  hashed recovery codes. Enforced at login once enabled.

### Authorization

`require_permission("users.manage")` resolves the **tenant context** from the URL's
`org_id`. It checks the caller's active membership, grants the role's permissions, sets the RLS
tenant for the transaction, and returns a `TenantContext`. The org ID is never taken from the
request body. Platform roles do **not** inherit client permissions (spec §19.2). Support access
to customer content is a later, audited, time-bound feature (Phase 9).

### API (spec §21.1–21.2)

`POST /auth/login | refresh | logout | forgot-password | reset-password | mfa/setup | mfa/verify |
mfa/disable`, `POST /auth/accept-invitation`, `GET /me`, `GET/PATCH /organizations/{org_id}`,
`GET/POST /organizations/{org_id}/users`, `PATCH/DELETE /organizations/{org_id}/users/{user_id}`,
`GET/POST /organizations/{org_id}/teams`, `PATCH/DELETE .../teams/{team_id}`,
`POST/DELETE .../teams/{team_id}/members[/{user_id}]`, `GET /organizations/{org_id}/audit-events`.
Platform: create organization + its first Client Admin invitation.

### Frontend

Login, MFA challenge, forgot/reset password, accept invitation, MFA setup in profile; an auth
provider holding the access token **in memory only** (silent refresh on load and on 401);
route guard; organization switcher only for multi-org users; role-aware navigation; users
and teams management; organization settings; permission-denied state.

### Tests

Password hashing/rehash, JWT validation (expiry, wrong key, `alg=none`), refresh rotation and
**reuse detection**, CSRF required, rate limiting, reset token single-use/expiry, TOTP + recovery
code single use, the permission matrix per role, **cross-tenant tests** (a CLIENT_ADMIN of org
A gets 404 for org B's users/teams), last-admin protection, audit records written for every
sensitive action.

**Exit (spec):** users sign in; access is org-scoped; permissions are enforced on the backend;
automated cross-tenant tests pass.

---

## Phase 3: Meta integration & onboarding ✅

**Status:** built and tested against the fake Meta transport (ADR 0009). Still needs a test
against real Meta once the app credentials exist. Moved to Phase 4: completing the Coexistence
SYNCING state from webhooks, and the connection test message (spec §7.2 step 14).

**Goal:** a Client Admin clicks "Connect WhatsApp", completes Meta's Embedded Signup popup,
and sees their numbers and templates in the dashboard.

### Backend modules: `meta_platform` (client) + `whatsapp_accounts` (registry)

- **Graph API client**: one place for the version (`META_GRAPH_API_VERSION`), timeouts, retries
  on 429/5xx with backoff, error mapping (Meta error code → our error kinds; raw errors never
  reach users), request logging without tokens. All calls are tested against recorded fixtures (no live calls in CI).
- **Embedded Signup v5**: `POST /meta/onboarding-sessions` creates a session (state nonce,
  hashed). The frontend launches FB JS SDK with `config_id` and returns `code` + session info to
  `POST /meta/onboarding-sessions/{id}/complete`. The backend exchanges the code **server-side**
  for a Business Integration System User (BISU) token.
- **Token vault**: tokens encrypted (AES-GCM/Fernet, key ref `META_TOKEN_ENCRYPTION_KEY_REF`,
  key id stored for rotation); never returned by any API; `debug_token` validation of scopes/expiry.
- **Onboarding state machine** (§7.6): CREATED → IN_PROGRESS → CODE_RECEIVED → TOKEN_EXCHANGED →
  ASSETS_DISCOVERED → WEBHOOK_SUBSCRIBED → (SYNCING for Coexistence) → VALIDATING → ACTIVE, with
  ACTION_REQUIRED / FAILED / DISCONNECTED. Every transition is stored and audited, and each state
  shows a next action.
- **Asset discovery & sync**: separate tables (`meta_connections`, `meta_business_portfolios`,
  `meta_messaging_accounts`, `meta_whatsapp_accounts`, `meta_account_links`,
  `meta_phone_numbers`, `meta_onboarding_sessions`, `meta_templates`), all Meta IDs as strings.
- **Webhook subscription** (`subscribed_apps`) per messaging account, verified.
- **Template sync**: periodic beat task + on-demand; stores components JSON, status, quality.
- **Coexistence**: flag per number, SYNCING state for history/contact sync, 20 msg/s cap recorded.
- **Reconnect/disconnect**: token revoke, state DISCONNECTED, audit.

### Frontend

WhatsApp Accounts page: connection list with state badges + next actions, "Connect" button
(loads FB SDK only on this page; CSP updated for `connect.facebook.net`), phone numbers
(display number, status, quality, Coexistence), templates with "Sync now", and a note that the customer pays Meta directly.

### Tests & risks

Fixture-based Graph client tests; state machine transition tests (illegal transitions
rejected); token never serialized (schema test); tenant isolation on all asset tables.
**Risk:** Meta approval delays. Mitigate with Track 0 and by building against Meta test assets.

**Exit:** a staging org connects several Meta assets; tokens verified; numbers and templates
synced; standard and Coexistence paths tested separately.

---

## Phase 4: Webhook receiver & Messaging Service ✅

Done, except the connection test message, which is still to build. See ADR 0010.
Media (Phase 4b) is built on its own branch; see ADR 0011.

**Goal:** messages flow both ways, exactly once from the customer's point of view, even when
Meta retries, workers crash, or the network fails.

### Inbound

```
Meta ─POST─▶ /api/v1/webhooks/meta
   1 verify X-Hub-Signature-256 (HMAC-SHA256 of RAW body, constant-time compare) ─ fail → 401
   2 persist webhook_events (dedup key UNIQUE) + outbox row, same transaction
   3 return 200 fast (no Meta calls, no media download, no automation here)
worker(webhooks queue): normalize → message.received / message.status / account.update / template.update
```

- GET verification (`hub.challenge` with verify token, constant time).
- Normalizer turns Meta's nested payloads into typed internal events; unknown types are stored
  as "unmapped" for review (Phase 9), never dropped silently.
- Status reconciliation: `message_status_events` with dedup key; provider state only moves
  forward (READ never goes back to DELIVERED, even when events arrive out of order).

### Outbound (`messaging` module)

- `SendMessageCommand` → validate (sender number ACTIVE, kill switch, customer-service window
  for free-form text, template approved) → `messages` row (QUEUED) + outbox → `outbound` worker
  → Meta → ACCEPTED_BY_META (wamid stored, unique).
- Separate **processing state** (QUEUED, SENDING, ACCEPTED_BY_META, RETRY_WAIT,
  UNKNOWN_OUTCOME, REJECTED, ABANDONED) and **provider state** (SENT, DELIVERED, READ, FAILED).
- **No blind resend**: a timeout after the request left becomes UNKNOWN_OUTCOME (it may have
  been delivered). It is resolved by a status webhook or a human, not by an automatic retry.
- Per-sender rate limiting (Redis token bucket) and the Coexistence 20 msg/s ceiling.
- `customer_service_windows` per (sender number, customer identity), re-checked at send time.
- Kill switches (number / org / platform) checked immediately before the Meta call (§24.4).
- **Media**: S3-compatible object storage (MinIO in dev), tenant-scoped keys, size/type
  allowlist, download of inbound media in a worker, signed short-lived URLs after a permission check.

### Tests

Signature (valid / tampered / missing / wrong secret), duplicate webhook → one message,
out-of-order statuses, worker crash mid-send (acks_late), timeout → UNKNOWN_OUTCOME (no
duplicate), window expiry, rate limiter, kill switch, cross-tenant media access.

**Exit:** end-to-end send/receive; statuses reconcile; duplicates never duplicate messages;
transient errors recover without blind duplicate sends.

---

## Phase 5: Contacts & CSV ✅

Built on its own branch; see ADR 0012. Differences from the plan below: no `PARENT_BSUID`
identity type yet (nothing sends it), and no "not a duplicate" dismissal list.

**Goal:** a business with no CRM can build and maintain its contact database in the app.

- Tables: `contacts`, `contact_phone_numbers` (E.164 via `phonenumbers`, primary flag,
  opt-in/suppression), `contact_channel_identities` (WA_ID, BSUID, PARENT_BSUID),
  `tags`, `contact_tags`, `custom_field_definitions`, `contact_custom_field_values`,
  `contact_merge_events`, `import_jobs`, `import_row_errors`, `export_jobs`.
- Duplicate detection (same normalized number / identity) and a **merge flow** that moves
  phones, tags, conversations and identities, keeps a merge record, and is audited.
- CSV import: upload to object storage → header mapping → preview of the first rows with
  validation → confirm → `bulk` worker in chunks → row-level outcomes (created / updated /
  skipped / error with sanitized value). File hash prevents accidental double import.
- CSV export: async job, filter snapshot, **formula-injection protection** (prefix `=`, `+`,
  `-`, `@`, tab, CR with `'`), expiring download link, audited.
- Search: trigram index (`pg_trgm`) on name/phone/email; keyset pagination; filter allowlist.
- Frontend: contact list, detail/edit, phones, tags, custom fields, import wizard, duplicate review.

**Exit:** usable contact database without ERP; imports show accurate row-level outcomes.

---

## Phase 6: Inbox & real-time updates ✅

Built on its own branch; see ADR 0013. Differences from the plan below: team-less conversations
(no default team) are admin-only, and assignment history lives in `conversation_events`, not
the audit log.

**Goal:** agents handle conversations from several sender numbers, as a team, in real time.

- Tables: `conversations` (sender number + customer identity + org, status OPEN/PENDING/
  RESOLVED, team, assignee, automation state, last in/out), `conversation_events`
  (every transition with actor and reason), internal notes.
- Routing: inbound message → find/create conversation for (sender number, identity); a
  RESOLVED conversation **reopens** (§11.4) and keeps its history.
- Visibility: Client Admin sees all; Manager sees managed teams; Agent sees assigned + own team
  queues. Enforced in queries, not in the UI. Leaving a team removes visibility immediately.
- Manual takeover: a human reply or "take over" pauses automation for the conversation; "resume" is explicit.
- Composer: free text inside the 24h window, templates outside it, media; never shows a message as sent before ACCEPTED_BY_META.
- **Real-time** via Server-Sent Events (one-way, works through Caddy, auto-reconnect):
  Redis pub/sub fan-out, events are hints (`{id, type, entity_id, ts}`); the client refetches
  via REST. The connection is authenticated with a short-lived stream ticket, and subscriptions are
  authorized server-side.
- Frontend: queues, list + filters, timeline, contact panel, assignment/status controls,
  notes, unread indicators, delivery ticks.

**Exit:** multi-number inbox; agents see only allowed teams; takeover pauses automated
replies; resolved conversations reopen correctly.

---

## Phase 7: Automation engine ✅

Built on its own branch; see ADR 0014. Differences from the plan below: rules are reordered with
up/down buttons rather than drag (the API takes the whole order, so drag can come later), and
"notify" only records an outbox event until notifications are built in Phase 9.

**Goal:** businesses define safe rules ("if first message contains 'price' → reply template X,
assign Sales") without writing code.

- Tables: `automation_rules` (versioned JSON definitions, validated by Pydantic schemas, **no
  executable expressions**), `automation_rule_numbers`, `automation_executions`, `automation_action_logs`.
- Triggers: message received, conversation opened/reopened, no reply after N minutes (beat).
- Conditions: keyword/regex (bounded, timeout-safe), sender number, business hours, contact tags, first message.
- Evaluation: rules by priority, **first match wins**; no match → default team routing.
- Actions call existing services (messaging, inbox, contacts): reply, assign, tag, note, notify.
- Safety: idempotent per (event, rule); loop prevention (ignore automation-generated
  messages); max actions per execution; cooldown per conversation; suppression during manual
  takeover; failed reply never counts as "answered"; dry-run mode.
- Frontend: rule list with drag priority, rule editor, test/dry-run panel, execution log.

**Exit:** first matching rule runs exactly once; no-match routes correctly; takeover suppresses replies; failures visible and recoverable.

---

## Phase 8: Bulk Messaging Jobs ✅

Built on its own branch on top of Phase 7; see ADR 0015. Differences from the plan below: the
job editor is one page with an audience check rather than a multi-step wizard, and the
auto-pause alert is an outbox event and audit entry until notifications arrive in Phase 9.

**Goal:** saved, reusable campaigns that can never send twice to the same recipient in a run.

- Tables: `bulk_jobs` (DRAFT/ACTIVE/ARCHIVED), `bulk_job_versions` (immutable), `bulk_runs`,
  `bulk_run_recipients` (UNIQUE (run, recipient_identity_key)), `bulk_run_events`, `meta_template_snapshots`.
- Run creation **snapshots** recipients, template and sender number. Editing the job later
  never changes a past or running run.
- Eligibility preview: suppression/opt-out, invalid numbers, duplicates, missing variables.
- Execution: scheduler (beat) → run QUEUED → `bulk` worker sends in batches through the
  Messaging Service (so rate limits, kill switches and quality pauses apply) → per-recipient states.
- Pause/resume/cancel via *_REQUESTED states checked between batches; automatic pause on
  number quality drop (§10.7) with alert.
- Frontend: job list, create/edit/clone wizard, eligibility preview, run monitor with
  progress and per-recipient errors, run history.

**Exit:** jobs edit and re-run without altering previous runs; immutable snapshots; pauses and failures never cause duplicate sends.

---

## Phase 9: Reports, notifications & platform operations ✅

Built on its own branch on top of Phase 8; see ADR 0016. Differences from the plan below:
`daily_report_summaries` is not needed yet, failed Celery jobs are covered by the dead outbox
events (tasks are started from events), the kill switch in the console is per number
(organization and platform switches already existed), and Sentry runs only if the operator
installs `sentry_sdk`.

**Goal:** admins can see how things are going, and operators can fix problems **without
touching the database**.

- Reports (§18): bulk outcomes, inbox volume/first-response/resolution time/reopens,
  automation matches/failures. SQL over indexed tables first; `daily_report_summaries` only if needed.
- Notifications: `notifications` table, in-app centre with unread count (SSE hint), email
  provider adapter (SES/SMTP) for selected events, user preferences.
- Platform console: organizations, connection health, **kill switches** (number/org/global),
  dead outbox events and failed jobs with **replay**, unmapped webhooks, audit search + export,
  time-bound **audited support access** to a customer's content.
- Observability: Prometheus metrics (queue depth, outbox lag, webhook lag, send outcomes),
  Sentry (`ERROR_MONITORING_DSN`), alert rules from §24.3.

**Exit:** admins and managers monitor day-to-day operation; operators diagnose and pause unsafe activity without database edits.

---

## Phase 10: Production hardening & launch

**Goal:** prove it works under load, under attack and under failure, then go live.

- Load tests (k6/Locust): webhook burst, inbox concurrency, 50k-recipient run; tune pools,
  worker concurrency, indexes (EXPLAIN ANALYZE).
- Security: OWASP ASVS L2 checklist, permission review per endpoint (automated route ↔
  permission inventory test), dependency + container scans, external pentest if budget allows.
- Resilience drills: kill a worker mid-run, restart Redis, restore a backup into staging, rotate encryption keys.
- Monitoring and alert routing tested end to end; runbooks (incident, rollback, key rotation, offboarding).
- Meta: App Review / Tech Provider status confirmed; Coexistence customer instructions.
- UAT with representative users; launch checklist (§28) signed off.

**Exit:** every §28 checklist item passes or has a formally accepted exception.

**Status (2026-12-18):** the code side is built: route access inventory and tests, key
rotation command, `load-webhooks` command, image scans, organization suspend/archive, runbooks,
ASVS L2 self-review and a [launch checklist](launch-checklist.md). Still open: drills and load
runs on staging, alert routing, Meta App Review, UAT, a penetration test decision, retention.

---

## Working agreement for every phase

1. Plan → ADR for any new decision → migration reviewed → code → tests → docs.
2. Definition of done (spec §26.6): tests (unit + integration + tenant isolation), OpenAPI
   and frontend types regenerated, audit events for sensitive actions, logs without secrets,
   `make check` green, docs updated.
