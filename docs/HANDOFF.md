# Handoff: state of the project and how to continue

Read this first if you are a new session (human or AI) picking up the work. Then read
`docs/roadmap.md` (the 10-phase plan), `docs/architecture.md`, and `docs/adr/`.

Last updated: 2026-12-17.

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
| 4 | Webhook receiver + Messaging Service | 🚧 **in progress** on branch `claude/phase4-wip-1797539763` |
| 5–10 | Contacts/CSV, Inbox, Automation, Bulk, Reports/ops, Hardening | planned in `docs/roadmap.md` |

At the time of writing, Phase 3 passed:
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
uv run celery -A app.workers.celery_app worker -Q default,webhooks,outbound,notifications --pool solo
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

## 5. Phase 4: design decided so far

### Already written (on the WIP branch, NOT yet tested, no migration yet)

- **`infrastructure/meta/client.py`**
  - `send_message(token, phone_number_id, payload) -> wamid`.
  - Connect errors (`ConnectError`, `ConnectTimeout`, `PoolTimeout`) raise
    `MetaTransientError`: the request never left, so a retry is safe.
  - Other transport errors (e.g. a read timeout) raise **`MetaOutcomeUnknownError`**: Meta may
    have delivered the message, so it must **never** be resent automatically (spec 10.6).
- **`infrastructure/meta/fake.py`**
  - `POST {phone}/messages` records sends in `sent_messages`.
  - Test hooks: `timeout_after_send` (delivers, then raises `ReadTimeout`) and
    `refuse_connection` (raises `ConnectError` before sending).
- **`infrastructure/rate_limit.py`:** `TokenBucket.take(key, per_second)` is a Lua token
  bucket. It returns the number of seconds to wait (0 means a token was taken).
- **`core/config.py`:**
  - `meta_webhook_max_body_bytes`;
  - `messaging_default_messages_per_second` (a safety cap; the lower of this and the number's
    own cap wins);
  - `messaging_max_send_attempts`, `messaging_sending_stuck_after_seconds`,
    `messaging_sweep_interval_seconds`, `messaging_paused_recheck_seconds`,
    `messaging_text_max_length`.
- **`modules/identity/permissions.py`:**
  - New `Permission.INBOX_SUPERVISE` (admins only, through `_ALL`). Phase 4 conversation
    endpoints require it, so agents cannot see every conversation before Phase 6 adds
    team-scoped visibility.
  - New `PlatformPermission.OUTBOUND_PAUSE` (super admin) for kill switches.
  - Check whether the frontend has a permission list or test that needs updating.
- **`modules/contacts/`** (minimal; Phase 5 extends it):
  - Tables: `Contact` and `ContactChannelIdentity` (type `wa_id` | `bsuid`, unique per org).
  - `resolve_whatsapp_identity(session, org, wa_id=, bsuid=, profile_name=)` is race-safe:
    it inserts inside a SAVEPOINT, catches `IntegrityError` and re-reads the row. It prefers
    the WA_ID identity and stores both identities on the same contact.
- **`modules/whatsapp_accounts/directory.py`:**
  - Tenant lookup for webhooks: `locate_phone_number(meta_phone_number_id, meta_waba_id)` (a
    WABA mismatch means UNMAPPED), `locate_messaging_account`, and
    `locate_phone_by_display_number` (used by quality webhooks).
  - Webhook updates: `apply_template_status_update` (updates the status and requests a full
    template sync) and `apply_phone_quality_update`.
  - `record_webhook_seen` sets `webhook_verified_at`.
  - `get_sendable_template(...) -> TemplateSpec`:
    - the template must be APPROVED, not removed, and in the same WABA as the sender;
    - BODY placeholders may be positional or NAMED;
    - media headers, header variables and URL-button variables are rejected for now.
  - `TemplateSpec.build_payload(body_parameters)`.
- **`modules/messaging/models.py`:**
  - `Conversation`: unique `(org, phone_number_id, identity_id)`. It carries status, the
    automation state, `last_inbound_at`, `last_outbound_at`, `last_message_at`, preview,
    `unread_count`, `window_expires_at` and `resolved_at`. The 24-hour customer service
    window lives here: a conversation is exactly one (sender number, customer identity) pair.
  - `Message`:
    - wamid is globally unique where not null;
    - `(org, correlation_key)` is unique where not null, and serves as the send idempotency
      key;
    - `processing_state` is used only for outbound messages (enforced by a CHECK
      constraint), and `provider_status` is stored separately;
    - partial indexes serve the sweeper.
  - `MessageStatusEvent`: append-only, with a unique `dedup_key` made of
    `wamid:status:timestamp`.
  - `OutboundPause`: a platform table without RLS, with scope `platform` or `organization`.
    The row's existence is the pause. Number-level pauses already exist as
    `meta_phone_numbers.sending_paused`.

### Still to build for Phase 4 (in this order)

1. **Migration**
   - Run `alembic revision --autogenerate` for the `contacts`, `contact_channel_identities`,
     `conversations`, `messages`, `message_status_events`, `outbound_pauses` and
     `webhook_events` tables.
   - Add an RLS enable/disable block for every **tenant** table (copy the pattern from
     `migrations/versions/20261217_fa58d09fcecc_whatsapp_accounts_registry.py`).
   - Import the new models in `migrations/env.py`.
2. **`modules/webhooks/`**
   - **`webhook_events`:** a platform table, no RLS.
     - Columns: `organization_id` (null until resolved), `field`, `meta_waba_id`,
       `meta_phone_number_id`, `payload` JSONB, `dedup_key` (UNIQUE), `processing_state`
       (received / processed / unmapped / unsupported / failed), `error_code`, `attempts`,
       `received_at`, `processed_at`.
     - Store **one row per `entry[].changes[]` item**. The dedup key is
       sha256(entry id + field + canonical JSON of value).
   - **`GET /api/v1/webhooks/meta`:**
     - Check `hub.mode == "subscribe"` and compare `hub.verify_token` with
       `META_WEBHOOK_VERIFY_TOKEN` in constant time.
     - Return `hub.challenge` as plain text; otherwise 403. Never log the token.
   - **`POST /api/v1/webhooks/meta`:**
     - Read the **raw body** first and enforce the maximum size.
     - Verify `X-Hub-Signature-256: sha256=<hex>`, an HMAC-SHA256 of the raw body with the
       **App Secret**, using `hmac.compare_digest`. In fake mode use `FakeMeta.APP_SECRET` if
       none is configured.
     - Only then parse the JSON.
     - In the same transaction, insert the rows with `ON CONFLICT (dedup_key) DO NOTHING` and
       add an outbox event `webhooks.received` with the row IDs.
     - Return 200 quickly.
     - On a bad signature: 401, plus a security log line without the payload.
     - Make sure no auth, CSRF or idempotency middleware blocks this route.
   - **Worker** on the `webhooks` queue:
     - Lock the row (`FOR UPDATE`); skip it unless it is `received`.
     - Normalize it, resolve the tenant via `directory` (never trust a tenant ID from the
       payload), `bind_tenant`, call the messaging/accounts handlers, then set the state.
     - Unknown fields become `unsupported` and are kept for review (Phase 9). An unmapped
       asset becomes `unmapped`, plus a log warning.
   - **Normalizer**, a pure function with unit tests:
     - Field `messages` contains:
       - `value.metadata.phone_number_id`;
       - `value.contacts[]`: `wa_id`, `profile.name`, possibly `user_id` (BSUID);
       - `value.messages[]`: `from`, `id`, `timestamp`, `type`, the type's object, `context.id`
         for replies;
       - `value.statuses[]`: `id`, `status`, `timestamp`, `recipient_id`,
         `biz_opaque_callback_data`, `errors[]`.
     - Coexistence fields: `smb_message_echoes` (business-app messages, stored as OUTBOUND with
       source `whatsapp_business_app`, never sent by our worker), `history`,
       `smb_app_state_sync` and `account_update`.
     - Other fields: `message_template_status_update` and `phone_number_quality_update`.
     - **Uncertain:** the exact BSUID field names and the history/echo payload shapes. Parse
       defensively and verify against Meta's docs or real payloads.
3. **`modules/messaging` services**
   - **`record_inbound`:**
     - Resolve the identity and get or create the conversation (`ON CONFLICT DO NOTHING`, then
       `SELECT ... FOR UPDATE`).
     - Insert the message with `ON CONFLICT (wamid) DO NOTHING`; a duplicate stops here.
     - Set `last_inbound_at` and `window_expires_at = max(old, ts + 24h)`. If the conversation
       was RESOLVED, reopen it (status OPEN, `resolved_at` cleared). Increase `unread_count`.
     - Add an outbox event `messaging.message_received` for Phase 7 automation.
     - History-sync messages never reopen a conversation or raise `unread_count`.
   - **`apply_status`:**
     - Find the message by wamid, else by `biz_opaque_callback_data`, which holds our message
       UUID (set on every send).
     - Insert the status event with `ON CONFLICT (dedup_key) DO NOTHING`.
     - Provider status only moves forward: SENT < DELIVERED < READ. FAILED applies unless the
       message is already READ.
     - If the message is in UNKNOWN_OUTCOME, SENDING or RETRY_WAIT, the send actually
       happened: set ACCEPTED_BY_META and store the wamid.
     - If the message is not found yet (the webhook raced the send result), raise a
       `TransientError` so the task retries. Once retries run out, mark the webhook row
       `failed` with `status_target_not_found`.
   - **`submit` (`OutboundCommand`):** content is text or template; sources are INBOX_AGENT,
     AUTOMATION, BULK_JOB and FUTURE_CONNECTOR.
     - Validate before queueing:
       - the organization is active;
       - `resolve_sender` succeeds (number, account and connection active; credential
         present);
       - no platform or org pause is active;
       - the recipient identity is a WA_ID;
       - text: the window is open;
       - template: `get_sendable_template` plus a parameter-count check.
     - `correlation_key` replays return the existing message. A different payload under the
       same key is a conflict.
     - Insert the message as QUEUED, plus an outbox event `messaging.outbound_queued`, routed
       to the `outbound` queue.
   - **`deliver`** (worker):
     - **Transaction 1**, with the message locked `FOR UPDATE`:
       - Only messages in QUEUED or RETRY_WAIT are processed.
       - Kill-switch check (platform, org, number). If paused, keep the state, set
         `next_attempt_at = now + recheck` and `last_error_code = <reason>`.
       - Re-check the window and the template; on failure set REJECTED.
       - Take a token from the bucket. If none is available, set `next_attempt_at` and
         re-enqueue with a countdown.
       - Otherwise set SENDING, increase `attempt_count`, set `sending_started_at`, and commit.
     - **Call Meta** outside any transaction. Send `biz_opaque_callback_data = message.id`.
     - **Transaction 2**, with the message locked again:
       - Success: ACCEPTED_BY_META with the wamid.
       - `MetaOutcomeUnknownError` or any unexpected exception: UNKNOWN_OUTCOME.
       - `MetaTransientError`: RETRY_WAIT with backoff; ABANDONED after the maximum attempts.
       - Any other `MetaApiError`: REJECTED with the error code; the diagnostic is stored but
         never shown to users.
   - **Sweeper** (beat, every 15 s, platform context):
     - Re-dispatch QUEUED or RETRY_WAIT messages whose `next_attempt_at` is due.
     - Move SENDING messages older than `messaging_sending_stuck_after_seconds` to
       UNKNOWN_OUTCOME (the worker crashed mid-call).
   - **Human resolution:** `POST .../messages/{id}/resolve` with `{action: retry|abandon,
     reason}`. It is allowed only from UNKNOWN_OUTCOME and is audited.
4. **Routes**
   - Prefix `/api/v1/organizations/{org}`, all requiring `INBOX_SUPERVISE`:
     - `GET /conversations`, `GET /conversations/{id}`, `GET /conversations/{id}/messages`
       (cursor pagination);
     - `POST /conversations/{id}/messages` (text or template; `Idempotency-Key` header becomes
       the correlation key);
     - `POST /messages` (start a conversation with a template to an E.164 number);
     - `POST /messages/{id}/resolve`.
   - Platform kill switches, requiring `OUTBOUND_PAUSE`, audited:
     - `GET /api/v1/platform/outbound-pauses`;
     - `PUT/DELETE /api/v1/platform/outbound-pauses/platform`;
     - `PUT/DELETE /api/v1/platform/outbound-pauses/organizations/{org}`.
   - Add a dev CLI `simulate-inbound` that signs and POSTs a fake webhook to the local API.
5. **Wiring**
   - Add `event_routes.py` entries and Celery beat entries (sweeper).
   - Add task modules to `celery_app` includes, and the routers to `api/v1/router.py`.
6. **Tests** (spec exit criteria):
   - signature valid / tampered / missing / wrong secret;
   - GET verification;
   - a duplicate webhook produces one message;
   - out-of-order statuses: READ then DELIVERED stays READ;
   - a status before the send result commits;
   - a worker crash leaves a message in SENDING, which the sweeper moves to UNKNOWN_OUTCOME;
   - a timeout after sending gives UNKNOWN_OUTCOME and **no second send**
     (`fake.sent_messages` has length 1);
   - a connection refused gives RETRY_WAIT and then a successful send;
   - window expired, so text is rejected but a template is allowed;
   - the rate limiter delays sends;
   - each of the three kill switches holds messages, and inbound messages are still stored;
   - an unmapped phone gives `unmapped`;
   - cross-tenant access gives 404; RLS on the new tables;
   - BSUID-only identities;
   - Coexistence echo stored and never sent.
7. **Docs:** write ADR 0010 (messaging states, no blind resend, window on the conversation,
   webhook row per change), update the architecture doc, and mark Phase 4 done in the roadmap.
8. **Phase 4b (media), separate commit:**
   - S3-compatible storage (MinIO in docker-compose) and a `message_media` table.
   - Download inbound media in a worker (Meta media URLs expire, so never store them as
     permanent).
   - Media states: UPLOADED, PROCESSING, AVAILABLE, FAILED, DELETED.
   - Short-lived signed URLs after a permission check; a size/type allowlist.

Also moved into Phase 4 from Phase 3:
- complete the Coexistence SYNCING state from webhooks;
- the connection test message (spec 7.2 step 14).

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
