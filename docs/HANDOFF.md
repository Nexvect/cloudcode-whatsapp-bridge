# Handoff: state of the project and how to continue

Read this first if you are a new session (human or AI) picking up the work. Then read
`docs/roadmap.md` (the 10-phase plan), `docs/architecture.md`, and `docs/adr/`.

Last updated: 2026-12-18.

## 1. What this project is

**CloudCode WhatsApp Bridge**: a multi-tenant SaaS on top of Meta's WhatsApp Business
Platform (Cloud API). Client companies (tenants) connect their own WhatsApp Business accounts
through Meta **Embedded Signup v5**. Then their staff can:

- chat with customers in a shared Inbox;
- run automations;
- send Bulk Messaging jobs with approved templates;
- see reports.

Every client pays Meta directly. Platform staff (Super Admin / Admin Support) manage
organizations.

The source of truth is the "CloudCode WhatsApp Bridge V1 Implementation Spec" (.docx), owned
by the project owner. It is **not** in this repository, which is public. Ask the owner for it
if you need exact wording. Spec section numbers (e.g. "spec 10.6") appear throughout the code
and docs.

## 2. Stack and standing decisions

- **Backend:** Python 3.13, `uv`, FastAPI, **sync** SQLAlchemy 2, Alembic, Postgres 16
  (RLS), Redis, Celery (worker + beat). Lint/type tools: `ruff`, `mypy --strict`-style,
  `import-linter`.
- **Frontend:** Next.js **static export** served by Caddy, TypeScript, TanStack Query,
  vitest, prettier and eslint. Its API types are generated from `frontend/openapi.json`.
- **Architecture: modular monolith.** Layers are enforced by import-linter:
  `main|cli > api|workers > modules > infrastructure > db > core`.
  - A module may import another module only via that module's `__init__.py` (its public API).
  - Architecture test: every `models.py` must be imported in `backend/migrations/env.py`.
    Non-ORM types therefore never live in a file named `models.py`; see
    `infrastructure/meta/graph_types.py`.
- **Tenancy, two locks:**
  - `TenantScopedRepository` always filters by organization.
  - Postgres RLS with FORCE. `bind_tenant(session, org_id)` re-applies the tenant on every
    transaction. `platform_scope(session)` is for narrow cross-tenant reads.
  - Child tables use composite FKs `(parent_id, organization_id)`, so a row can never point
    into another tenant.
  - The app's DB user must **not** be a superuser, because superusers bypass RLS.
- **Side effects use the transactional outbox:**
  - Write an `outbox.add_event(...)` row in the same transaction as the change.
  - The relay (beat, every 2 s) publishes the event to Celery.
  - Routes from event to task are listed in `backend/src/app/workers/event_routes.py`.
  - Consumers are idempotent: use `mark_event_processed`, or let a state machine provide the
    idempotency.
- **Celery tasks:** base class `AppTask` auto-retries `TransientError` with backoff and jitter.
  Tasks receive IDs or envelopes, never ORM objects.
- **Auth (ADR 0008):**
  - Argon2id passwords.
  - 15-minute access JWT held in memory; rotating HttpOnly refresh cookie; CSRF double-submit
    (`cc_csrf` cookie); TOTP MFA.
  - `require_org_access(Permission.X)` returns 404 for non-members and 403 for a missing
    permission.
  - The permission catalogue is in code: `modules/identity/permissions.py`.
- **Audit:** append-only `audit_events`, written via `record_audit(...)` in the same
  transaction.
- **Errors:** one error shape. `AppError` subclasses each carry a `code`; Meta's raw errors
  never reach users.
- **Secrets:** never in git; `.env` is gitignored. Meta tokens are encrypted (Fernet
  `SecretBox`) and never returned by any API or written to logs. Test-only fake keys are
  marked `# gitleaks:allow`. Run gitleaks before committing.
- **Commits:** end every message with these trailers:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
  `Claude-Session: https://claude.ai/code/session_012DpATYAWkj59xKdbEGQLAP`
  (or your own session link). Put no model names anywhere else in commits or code.

## 3. Status by phase

| Phase | What | State |
| --- | --- | --- |
| 1 | Foundation (layers, outbox, RLS, idempotency keys, CI, Docker, Caddy) | ✅ on `main` |
| 2 | Identity, orgs, RBAC, teams, audit + dashboard screens | ✅ on `main` |
| 3 | Meta Graph client, fake Meta, Embedded Signup, onboarding pipeline, templates | ✅ on `main` (commit `bcd5ac2`) |
| 4 | Webhook receiver + Messaging Service | ✅ on `main` (PR #2). The connection test message is still to build |
| 4b | Media in messages | ✅ on `main` (PR #3) |
| 5 | Contacts and CSV import/export | ✅ on `main` (PR #4) |
| 6 | Shared inbox and live updates | ✅ on `main` (PR #5) |
| 7 | Automation rules | ✅ on `main` (PR #6) |
| 8 | Bulk messaging | ✅ on `main` (PR #7) |
| 9 | Reports, notifications, platform console, support access, metrics | ✅ on `main` (PR #8) |
| 10 | Hardening: route access inventory, key rotation, load command, image scans, organization status, runbooks | ✅ on `main` (PR #9); staging and owner items open (`docs/launch-checklist.md`) |
| UI 1 | UI revamp Phase 1: design tokens, light and dark themes, component kit, new app shell, ⌘K palette, toasts, optimistic helper, confirm dialogs | ✅ merged; see `docs/ui-revamp/roadmap.md` |
| UI 2 | UI revamp Phase 2: full-height inbox, virtualised list and timeline, cursor paging, Reply/Note composer, template combobox, optimistic send with retry, keyboard shortcuts | ✅ see `docs/ui-revamp/roadmap.md`, "What Phase 2 delivered" |
| UI 3 | UI revamp Phase 3: retryable load errors, home setup checklist, automation rules with instant on/off and reorder, rule editor as When / If / Then, contacts table with bulk tag and a 4-step import, bulk job editor in steps, reports with charts and CSV, settings overview, save bar and tables, notifications by day, password show/hide, system status, axe checks in both themes | 🟡 draft, see `docs/ui-revamp/roadmap.md`, "What Phase 3 delivered" |

At the time of writing, Phase 10 passes 529 backend tests and 96 frontend tests; UI revamp Phase 1 brings the frontend to 113, Phase 2 to 137, Phase 3 to 193. Phase 9 passed 509 backend tests and 94 frontend tests. Phase 8 passed 480 backend tests and 85 frontend tests. Phase 7 passed 447 backend tests and 72 frontend tests. Phase 6 passed 389 backend tests and 59 frontend tests (Phase 5: 358
backend, 44 frontend) (Phase 4b: 292
backend tests; Phase 4 alone: 229). Phase 3 passed:
- backend: ruff, mypy, lint-imports, `alembic check`, 184 pytest tests;
- frontend: 28 vitest tests, typecheck, lint and build;
- a Playwright browser smoke test against fake Meta.

## 4. Running it locally (without Docker)

```bash
# Postgres 16 and Redis must be running. In the original dev container:
redis-server --daemonize yes
su postgres -c "/usr/lib/postgresql/16/bin/pg_ctl -D /var/lib/pgtest/data -l /var/lib/pgtest/pg.log start"

cd backend
cp ../.env.example .env        # then fill values; keep META_CLIENT_MODE=fake
uv sync
uv run alembic upgrade head
uv run python -m app.cli create-platform-admin --email admin@example.com --name "Admin"
uv run uvicorn app.main:create_app --factory --port 8000
uv run celery -A app.workers.celery_app worker -Q default,webhooks,outbound,media,notifications --pool solo
uv run celery -A app.workers.celery_app beat

cd ../frontend && pnpm install && pnpm dev     # or: pnpm build (static export to out/)
```

With `META_CLIENT_MODE=fake`, Meta is simulated by `infrastructure/meta/fake.py`
(`FakeMeta`, an `httpx.MockTransport`). On **Settings → WhatsApp accounts**, pick a scenario
and press Connect. Scenario codes are `fake-<standard|coex|noscope|badcode>-x`. Fake mode is
refused outside the local and test environments.

**Checks (run all of them before every commit):**

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy src tests \
  && uv run lint-imports && uv run alembic check && uv run pytest -q
cd frontend && pnpm typecheck && pnpm lint && pnpm format:check && pnpm test && pnpm build
```

After changing API schemas, regenerate `frontend/openapi.json` and `schema.gen.ts`; see the
frontend package scripts. Do not leave a stray `backend/openapi.json` behind.

## 5. Phase 4: what was built and what is left

Design and reasons: ADR [0010](adr/0010-messaging-and-webhooks.md). Code: `modules/webhooks`
(receiver, normalizer, processor) and `modules/messaging` (inbound, outbound, pauses, service,
routes). Migration `4b38af16251e` adds contacts, conversations, messages, status events,
webhook events and outbound pauses, with RLS on the tenant tables.

Dev helper: `uv run python -m app.cli simulate-inbound --phone-number-id … --waba-id …
--text "Hi"` signs and posts a fake customer message to the local API (local/test only).

Choices made without the spec (check with the owner):
- a send with an unknown outcome is never retried automatically; a person resolves it;
- echo and history messages are stored as ACCEPTED_BY_META;
- any status webhook for a message proves the send happened;
- platform/org pauses refuse new sends (409) and hold queued ones; a number pause does the same;
- history progress 100 marks the Coexistence sync COMPLETED;
- BSUID-only customers cannot be messaged yet;
- the inbox API needs `inbox.supervise` (org admins only today);
- `account_update` webhooks are stored only; acting on them is Phase 9.

Still to build:
1. The connection test message (spec 7.2 step 14).
2. Expiring the Coexistence 24-hour sync deadline.
3. Check the BSUID, echo/history and phone quality payload shapes against real Meta.

## 5b. Phase 4b: media

Design and reasons: ADR [0011](adr/0011-message-media.md). Code: `infrastructure/storage.py`,
`modules/messaging/media.py` (fetch worker, upload, links, delete, sweeper) and
`media_types.py` (allowlist, magic-byte checks, safe file names). Migration `7972c9275b55`
adds `message_media` with RLS. New worker queue `media`; beat runs `messaging.sweep_media`
every 5 minutes. docker-compose adds `minio` and a one-off `storage-init` that creates the
bucket (`python -m app.cli ensure-storage-bucket`).

API: `POST /organizations/{id}/media` (raw body, `Content-Type` = the file's type,
`?filename=`), `GET /media/{id}`, `GET /media/{id}/download-url`, `DELETE /media/{id}`, and a
`{"type": "media", "media_id": …, "caption": …}` message. Messages now include `media`.

Choices made without the spec (check with the owner):
- limits: images JPEG/PNG 5 MB; audio AAC/AMR/MP3/M4A/OGG 16 MB; video MP4/3GP 16 MB;
  documents PDF/text/Office 100 MB; stickers WebP 500 KB (received only);
- download links last 300 seconds and always download, never display;
- uploads never attached to a message are deleted after 24 hours;
- received files are kept until someone deletes them (no retention period yet);
- a number with no working connection fails its downloads (`sender_<reason>`), no retry;
- the media endpoints need `inbox.supervise`, like the rest of the inbox API;
- a received file cannot be sent back out; only an organization's own uploads can;
- no antivirus scan.

## 5c. Phase 5: contacts and CSV

Design and reasons: ADR [0012](adr/0012-contacts-and-csv.md). Code: `modules/contacts`
(`records.py` contacts, phones, tags, fields; `merge.py`; `imports.py`; `exports.py`;
`csv_io.py`; `phones.py`; `tasks.py`; `routes.py`) and `messaging.move_contact_conversations`.
Migration `b8303702a1ca` adds ten tables with RLS and creates `pg_trgm`. Beat runs
`contacts.sweep_jobs` every 5 minutes on the `bulk` queue. Frontend: `features/contacts` and
`/contacts/`, `/contacts/view/?id=`, `/contacts/duplicates/`, `/contacts/import/`,
`/contacts/fields/`.

Choices made without the spec (check with the owner):
- import and export need `contacts.manage`; agents can only read contacts;
- every imported row needs a phone number, and rows match existing contacts by number only;
- national numbers (like 0300…) need a default country chosen in the import;
- files must be UTF-8; comma, semicolon or tab is detected; limits 10 MB, 50,000 rows,
  50 columns, 1,000 characters per cell;
- empty cells never erase existing data; missing tags are created by the import;
- an import can set opt-in but never suppression;
- the same file (same SHA-256) is refused unless the uploader confirms;
- the uploaded file is deleted when the import ends; uploads never started are cancelled
  after a day;
- exports are kept one day behind a 5-minute audited link; every cell is neutralized, so
  numbers appear as `'+92…` (the importer strips the `'`);
- merges are final; conversations move shortly after through an outbox event;
- an inbound WhatsApp sender joins an existing contact that already has that number.

## 5d. Phase 6: shared inbox and live updates

Design and reasons: ADR [0013](adr/0013-inbox-and-live-updates.md). Code: `modules/messaging`
(`inbox.py` visibility and actions, `history.py` events and automation pause, `live.py` hints,
routes), `infrastructure/realtime.py` (Redis publish after commit, tickets, SSE loop),
`teams/directory.py`. Migration `9e44f7a3232f` adds `conversation_events` and
`conversation_notes` with RLS and puts existing conversations in the default team. Caddy proxies
`/api/v1/organizations/*/inbox/stream` unbuffered and uncompressed. Frontend: `features/inbox`
and `/inbox/?id=`.

Choices made without the spec (check with the owner):
- admins see every conversation; team managers see all of their teams'; agents see their teams'
  unassigned conversations and their own; leaving a team hides them at once;
- new conversations go to the default team; with none, only admins see them;
- agents can only take an unassigned conversation or give back their own; managers assign within
  their team and move from their team to any active team; admins assign any eligible member;
- moving to another team unassigns someone who is not in it;
- a customer reply reopens a resolved conversation (same team) and turns pending into open; it
  drops an assignee who can no longer handle it;
- a person replying, or "take over", pauses automations until someone resumes them;
- notes are internal, cannot be edited or deleted; unread counts are shared by the team;
- agents can read the template list (to reply after 24 hours) but not WhatsApp accounts;
- starting a new conversation, deciding unknown sending outcomes and deleting files stay
  admin-only;
- live hints are best effort and carry no content; the screen also refreshes every minute;
- stream tickets last 30 seconds and work once; a stream lasts 15 minutes, pings every 20 seconds,
  re-checks access every 30 seconds; no limit on streams per person yet;
- assignment and status history is in `conversation_events`, not the audit log;
- the retry sweeper does not publish hints; platform staff cannot open the stream.

## 5e. Phase 7: automation rules

Design and reasons: ADR [0014](adr/0014-automation-rules.md). Code: `modules/automation`
(`definition.py` rule shapes, `matching.py` conditions, `engine.py` runs, `conversation_ops.py`
actions, `service.py` and `routes.py` the API under `/organizations/{id}/automation`, `tasks.py`),
`modules/messaging/automation_support.py` (what the engine may read and change in a
conversation). Migration `1e4d8a02b76b` adds `automation_rules`, `automation_rule_numbers`,
`automation_executions` and `automation_action_logs` with RLS. Settings:
`AUTOMATION_MAX_RUNS_PER_CONVERSATION_HOUR` (10) and `AUTOMATION_NO_REPLY_INTERVAL_SECONDS` (60).
Frontend: `features/automation`, `/automations/`, `/automations/edit/?id=` and
`/automations/log/`.

Choices made without the spec (check with the owner):
- "conversation opened" means the customer's first message in that conversation; "reopened"
  means a message that reopened a resolved one;
- only customer messages trigger rules; replies from agents or rules never do;
- rules run by priority and the first live match acts; the rest are skipped;
- a dry-run rule records what it would do and does not stop the rules below it; new rules start
  in dry run in the editor;
- no match records nothing and keeps the default team routing;
- manual takeover skips the whole run (recorded as skipped), not just the reply;
- cooldown is per rule and conversation, 600 seconds by default; at most 10 runs per
  conversation per hour across all rules;
- no-reply fires once per waiting period (a new customer message starts a new one), checks every
  60 seconds and looks back 24 hours; a failed reply does not count as answered, but one still
  queued or sending does (so the rule cannot add a second reply on top);
- at most 10 conditions and 5 actions, one reply, one team move and one assignment per rule;
- team, person, tag, template and number ids are checked on save and again at run time; a
  removed one fails that action only and the others still run;
- an assignment to someone outside the conversation's team fails; a team move unassigns someone
  who is not in the new team;
- notes from rules have no author; rule actions show in conversation history as system events
  with the reason `automation_rule`;
- "notify" only writes an `automation.notification_requested` outbox event; nothing delivers it
  until Phase 9;
- regex patterns are at most 200 characters and time out after 50 ms (counted as no match);
- reordering uses up/down buttons, not drag;
- agents can read rules and the run log (`automation.read`); only roles with
  `automation.manage` change them; logs keep no message text.

## 5f. Phase 8: bulk messaging

Design and reasons: ADR [0015](adr/0015-bulk-messaging.md). Code: `modules/bulk`
(`definition.py` job shapes, `eligibility.py` who may be sent to, `runner.py` preparing and
sending batches, `service.py` and `routes.py` the API under `/organizations/{id}/bulk`,
`tasks.py`), `modules/contacts/audience.py` (the audience query), `modules/messaging/bulk_support.py`
(delivery read back from messages) and template snapshots in
`modules/whatsapp_accounts/directory.py`. Migration `5b92008f52ce` adds `bulk_jobs`,
`bulk_job_versions`, `bulk_runs`, `bulk_run_recipients` and `bulk_run_events` with RLS. Settings:
`BULK_BATCH_SIZE` (100), `BULK_MAX_IN_FLIGHT` (200), `BULK_TICK_INTERVAL_SECONDS` (5) and
`BULK_MAX_RECIPIENTS_PER_RUN` (50,000). Frontend: `features/bulk`, `/bulk-messaging/`,
`/bulk-messaging/edit/?id=`, `/bulk-messaging/run/?id=` and `/bulk-messaging/runs/`.

Choices made without the spec (check with the owner):
- jobs send only to contacts who opted in, unless the job allows unknown consent; opted-out and
  suppressed numbers are never sent to;
- a contact is reached on their primary number (otherwise their oldest one); the same number in
  two contacts is sent to once;
- variables come from fixed text, the contact name or a contact field; an empty value uses the
  fallback, or leaves the contact out; values have new lines and repeated spaces collapsed
  because Meta refuses them, and may be at most 1024 characters;
- audiences are all contacts, any of up to 50 tags, or up to 1000 contact ids, minus excluded
  tags; one run holds at most 50,000 recipients and a bigger audience fails the run;
- one unfinished run per job; starting needs the version the person previewed;
- runs can be scheduled up to 30 days ahead; a time in the past starts now;
- batches of 100, at most 200 messages waiting to send at once, checked every 5 seconds;
- the run pauses itself when the number's quality drops below its rating at the start (unknown
  counts as green), the number can no longer send, the template's content changed in Meta, or
  the template or organization can no longer be used; a red number cannot start or resume a run;
- a kill switch or number pause holds the run without failing anyone, and it carries on by
  itself when sending is allowed again;
- resuming after a template change is refused: start a new run so the new wording is reviewed;
- pause and cancel take effect at the next batch; messages already queued still go out;
- the auto-pause alert is a `bulk.run_auto_paused` outbox event plus a system audit entry;
  nothing delivers it until notifications in Phase 9;
- a run stuck preparing for over 2 minutes is prepared again;
- admins and managers can use bulk messaging (`bulk.manage`, `bulk.reports.read`); agents cannot;
- the job editor is one page with an audience check, not a multi-step wizard.

## 5g. Phase 9: reports, notifications and platform operations

Design and reasons: ADR [0016](adr/0016-reports-notifications-operations.md). Code:
`modules/reports` (periods and the API under `/organizations/{id}/reports/...`) calling
`messaging/reports.py`, `bulk/reports.py` and `automation/reports.py`; `modules/notifications`
(rows, preferences, email requests, consumers of assignment, automation notify, bulk auto-pause
and connection events); `modules/operations` (platform console under `/platform/operations`,
support access under `/platform/support-access` and `/organizations/{id}/support-access`,
`metrics.py`); `identity/support_access.py`; platform audit search and export in
`audit/routes.py` (`/platform/audit-events`); `api/metrics.py` and
`infrastructure/monitoring.py`. Migration `91f98f664b14` adds `notifications`,
`notification_preferences` and `support_access_grants` with RLS, plus report indexes. Alert
rules: `deploy/prometheus/alerts.yml`. Frontend: `features/reports` (`/reports/`),
`features/notifications` (bell in the top bar, `/notifications/`), `features/platform`
(`/platform/operations/`, `/platform/audit/`) and `/settings/support-access/`; the
organization audit log has an Export CSV button.

Choices made without the spec (check with the owner):
- reports cover whole days in the organization's time zone, at most 92 days; the inbox report
  can be narrowed to one team; agents cannot see reports;
- first response is the first inbox reply by a person after the conversation opened;
  automation and bulk messages do not count; the bulk report lists at most 200 runs;
- in-app notifications are on for every kind; email is on by default only for "bulk run
  paused itself" and "WhatsApp connection needs attention"; people can change both per kind;
- assigning a conversation to yourself does not notify you; an automation "notify" reaches only
  active members of this organization;
- the bell checks every 60 seconds, and at once on a personal hint while the inbox is open;
- Admin Support can read the console, search and export audit, and open support access;
  only Super Admin can replay events, process webhooks again or pause a number;
- the console never shows event or webhook payloads;
- support access is read-only (GET and HEAD), needs a reason of at least 10 characters, lasts
  60 minutes by default and at most 240, one open grant per person per organization; the
  organization sees it in Settings and in its audit log, and admins can end it;
- audit export gives at most 10,000 rows, neutralises spreadsheet formulas and is audited;
- `/metrics` is off unless `METRICS_TOKEN` is set and is not routed by Caddy; metrics are
  written by hand, so no new package was added;
- error monitoring needs `ERROR_MONITORING_DSN` and the `sentry-sdk` package, which is not in
  the lock file; nothing is sent without both;
- Meta `account_update` webhooks (bans, restrictions) are still only stored for review.

## 5h. Phase 10: hardening and launch

Design and reasons: ADR [0017](adr/0017-hardening-and-launch.md). Code: `api/inventory.py`
and `scripts/route_inventory.py` (writes `docs/security/route-inventory.md`; tests in
`tests/architecture/test_route_inventory.py` and `tests/integration/test_route_access.py`);
`infrastructure/key_rotation.py`, `identity/secrets.py`, `whatsapp_accounts/secrets.py`,
`outbox.rotate_payload_secrets` and `operations/key_rotation.py` behind
`python -m app.cli rotate-encryption-keys`; `python -m app.cli load-webhooks`;
`OrganizationService.set_status` behind `PUT /platform/operations/organizations/{id}/status`
(the console's organization panel has a status control); a `containers` job in
`.github/workflows/security.yml`. Docs: `docs/runbooks/` (incident, rollback, key rotation,
organization offboarding, resilience drills), `docs/security/asvs-l2.md`,
`docs/launch-checklist.md`. No migration.

Choices made without the spec (check with the owner):
- when you add a public route, add it to `PUBLIC_ROUTES` in `api/inventory.py` with a reason,
  then run `uv run python scripts/route_inventory.py ../docs/security/route-inventory.md`;
- load is measured with our own `load-webhooks` command instead of k6 or Locust (no new tool);
  it runs only in local/test and only against this machine or a container next to it;
- the image scan fails only on CRITICAL problems that have a fix; HIGH ones are listed;
- only Super Admin (`platform.operations.manage`) can suspend, archive or reactivate an
  organization, with a reason of at least 3 characters; any status can go to any other;
- suspending rejects messages still waiting to go out (it does not hold them) and pauses bulk
  runs; to hold messages instead, pause the organization's sending;
- nothing deletes an organization's data; retention is the owner's decision.

Not done here, because it needs a staging server or the owner: the drills and load runs on
staging, alert routing to a person, Meta App Review, UAT, a penetration test, retention
periods. See `docs/launch-checklist.md`.

## 5i. UI revamp Phase 1 (frontend only)

Plan and choices: [ui-revamp/roadmap.md](ui-revamp/roadmap.md), section "What Phase 1
delivered". Code: `frontend/src/app/globals.css` (tokens; use `text-fg`, `text-fg-muted`,
`bg-surface`, `border-line`, `bg-danger-subtle` and the like, never `text-gray-600`),
`frontend/src/components/ui/` (the kit), `frontend/src/components/app-shell/` (sidebar, top
bar, ⌘K palette, theme switch), `frontend/src/lib/theme/` and
`frontend/src/lib/query/optimistic.ts`. No backend change.

How to use the new pieces:
- a risky action asks first with `const confirm = useConfirm()` and
  `await confirm({ title, confirmLabel, tone: "danger" })`; tests that render such a page wrap
  it in `<ConfirmProvider>`;
- a small, safe change that should feel instant uses `useOptimisticMutation`; never for the
  "never optimistic" list in the roadmap;
- errors that are not tied to a form go to `notifyError(error, "Could not …")` (a toast);
- a raw palette class anywhere in `src/` fails `pnpm test`.

## 5j. UI revamp Phase 2 (inbox, frontend only)

Details: [ui-revamp/roadmap.md](ui-revamp/roadmap.md), "What Phase 2 delivered". Code:
`frontend/src/features/inbox/`. No backend change.

- Lists and messages are infinite queries; patch the cache with `patchConversationPages` and
  `insertMessage` rather than writing a page shape by hand.
- Every pattern B inbox change uses `inboxKeys.changes(org)` as its mutation key; that is how
  `handleHint` knows to hold back list refreshes.
- Pages can add ⌘K entries with `usePageCommands([...])`.
- TanStack Virtual reads the scroll root's size, which jsdom reports as 0. `vitest.setup.ts`
  gives elements with `data-virtual-root` a fake size; put that attribute on any new
  virtualised scroll root.

## 5k. UI revamp Phase 3 (frontend only)

Details: [ui-revamp/roadmap.md](ui-revamp/roadmap.md), "What Phase 3 delivered", including
what is left. No backend change.

- Show a failed query with `<QueryError query={q} what="…" />`, not `FormError`; keep
  `FormError` for mutation errors.
- Quick rule changes go through `useRuleQuickActions`; they share one mutation key and scope
  per organization, so a toggle and a reorder never race each other.
- `app/__tests__/accessibility.test.tsx` runs axe on key screens in both themes. Add a screen
  there when you rebuild it; give the fetch stub a bare array for plain lists and
  `{items, next_cursor}` only for paged ones.
- New pieces: `Stepper` for multi-step flows, `SaveBar` for settings forms, `BarChart` for
  small charts, `SkeletonTableRows` in the table kit, and `lib/csv.ts` (`toCsv`, which escapes
  formula-like cells, and `downloadCsv`).
- `useBulkTag` changes one tag on many contacts with one request per contact; swap it for a
  bulk endpoint if the API grows one.

## 6. What the owner must supply for real Meta (later)

- Meta App ID, **App Secret**, Embedded Signup **configuration ID**, and a **webhook verify
  token** (any long random string; the same value goes into Meta's webhook settings).
- A public HTTPS callback URL: `https://<domain>/api/v1/webhooks/meta`.
- Set `META_CLIENT_MODE=graph`.
- Not yet verified against real Meta:
  - the exact Embedded Signup v5 `extras`;
  - the Coexistence webhook payload shapes;
  - the BSUID field names.

## 7. Gotchas already hit (save yourself the time)

- Postgres `now()` is the **transaction** time, so rows created in one transaction tie on
  `created_at`. Order by a column that is set explicitly (e.g. `completed_at`), or by
  UUIDv7 `id`.
- Advisory locks do not survive commits on pooled connections. Use the Redis lock
  (`infrastructure/locks.py`) for "only one worker per X".
- gitleaks flags `<something>_key = ...` followed by a number as a generic API key. Rename
  the variable rather than suppressing the rule.
- Frontend tests need the global `afterEach(cleanup)` (already in `vitest.setup.ts`).
- Controlled checkboxes plus refetch confuse Playwright's `uncheck()`. The UI uses
  Pause/Resume buttons instead.
