# Architecture

## Style: modular monolith

One codebase and one deployable image, split into **modules** with hard boundaries. It is one
program to run, debug and deploy, but the code is organised so that any module could become a
separate service later without a rewrite. ADR: [0001](adr/0001-modular-monolith.md).

```
          ┌──────────────────────── app.main (composition root) ───────────────────────┐
          │                                                                            │
   app.api (HTTP: middleware, error handlers, routers)      app.workers (Celery app, beat, routing)
          │                                                                            │
          └──────────────────────────────▶ app.modules ◀───────────────────────────────┘
                                organizations │ (later: identity, whatsapp_accounts,
                                              │  contacts, conversations, campaigns, ...)
                                              ▼
                                     app.infrastructure  (outbox, idempotency, redis, web deps)
                                              ▼
                                           app.db        (base model, sessions, tenancy / RLS)
                                              ▼
                                          app.core       (config, logging, errors, ids, time)
```

Arrows point in the only allowed import direction. `lint-imports` fails the build otherwise.

## Process roles (same image, different command)

| Process | Command | Job |
| --- | --- | --- |
| api | `uvicorn app.main:create_app --factory` | HTTP requests. Fast, no slow side effects. |
| worker | `celery ... worker -Q <queues>` | Runs tasks: event handlers, sending, imports |
| beat | `celery ... beat` | The clock. Schedules periodic tasks. **Exactly one** |
| migrate | `alembic upgrade head` | One-shot before a release |

## Request lifecycle

```
request ─▶ RequestContextMiddleware   assigns/validates X-Request-ID, binds it to every log line
        ─▶ SecurityHeadersMiddleware  CSP, nosniff, frame-deny, HSTS (non-local)
        ─▶ route                      validates input (Pydantic, extra="forbid")
        ─▶ dependencies               DB session, principal, Idempotency-Key
        ─▶ service                    business rules; ONE transaction:
                                         data rows + outbox event (+ idempotency record)
        ─▶ commit ─▶ response
errors  ─▶ exception handlers ─▶ {"error": {"code", "message", "details", "request_id"}}
```

## Reliable side effects: transactional outbox

Problem: "save to DB, then send to the queue" fails halfway if the process dies between the two
steps. The record is saved, but the event is lost. Or the event is sent while the DB rolls back.

Solution ([ADR 0003](adr/0003-transactional-outbox.md)):

1. The service writes the event into `outbox_events` **in the same transaction** as the data.
   Both are saved, or neither is.
2. Beat runs `maintenance.relay_outbox` every 2 s. It claims due rows with
   `FOR UPDATE SKIP LOCKED` (several relays never grab the same row), publishes them to Celery,
   and marks them `published`. Failures retry with exponential backoff, then become `dead`.
3. Delivery is **at-least-once**, so handlers must be idempotent. `mark_event_processed()` inserts
   `(event_id, handler)` into `processed_events`. A duplicate delivery hits the primary key and is skipped.

The request ID travels inside the event envelope, so one ID links the HTTP request to every log
line in the background work it caused.

## Multi-tenancy: two locks

Every business row belongs to one organization (`organization_id`).

1. **Application lock**: `TenantScopedRepository` adds `WHERE organization_id = :current` to
   every query and refuses to add rows for another tenant.
2. **Database lock**: Postgres Row-Level Security (`FORCE`d) with the policy
   `organization_id = current_setting('app.current_organization_id')`. A forgotten filter
   returns **zero rows**, not another customer's data.

The app's DB role is **not** a superuser, because superusers bypass RLS. Platform-wide jobs
(outbox relay, purges) opt out explicitly with `set_platform_context()`. ADR [0004](adr/0004-postgres-rls-tenancy.md).

## Sign-in, sessions and permissions

```
 browser memory: access token (JWT, 15 min)        HttpOnly cookie: refresh token (30 days)
        │ Authorization: Bearer ...                         │ only sent to /api/v1/auth/*
        ▼                                                   ▼
 get_current_principal ── session row still active?   POST /auth/refresh + X-CSRF-Token
        │                                               rotates the token; reuse ⇒ revoke family
        ▼
 require_org_access(Permission.X) ── member of the org in the URL?  no ⇒ 404
        │                            role grants X?                no ⇒ 403
        ▼
 bind_tenant(session, org_id) ⇒ RLS active for every transaction of this request
```

Roles live in code (`identity/permissions.py`), not in the database. New routes must use
`require_org_access`; the organization ID always comes from the URL, never from the body.
Sensitive changes write an append-only `audit_events` row in the same transaction.
ADR [0008](adr/0008-auth-sessions-permissions.md).

## Meta integration

```
browser ─ FB SDK popup ─▶ code + session info ─▶ POST …/onboarding-sessions/{id}/complete (202)
                                                    │ code encrypted + outbox event
                                                    ▼
Celery: OnboardingPipeline.advance()  (Redis lock, commit after every step, resumable)
  exchange code → discover assets → subscribe webhooks → prepare numbers → validate → ACTIVE
                    │
                    └── MetaGraphClient (infrastructure/meta) ── live Graph API | FakeMeta
```

Tokens are stored only as ciphertext (`CredentialVault`) and never appear in any API
response or log. Every state change goes through `lifecycle.move_to`, which is audited.
`META_CLIENT_MODE=fake` runs everything without Meta. ADR [0009](adr/0009-meta-integration.md).

## Messaging and webhooks

```
Meta ─POST─▶ /api/v1/webhooks/meta  (signature, size cap, one row per change, outbox, 200)
                 ▼  webhooks queue
           normalize → inbound message | status | echo/history | phone/account change

API ─▶ POST …/messages ─▶ messages (QUEUED) + outbox ─▶ outbound queue
           Deliverer: lock, re-check pauses/sender/window/template/rate limit,
           SENDING + commit ─▶ Meta ─▶ ACCEPTED_BY_META | RETRY_WAIT | REJECTED | UNKNOWN_OUTCOME
```

A send whose answer was lost becomes UNKNOWN_OUTCOME and is never retried automatically; a
status webhook or a person resolves it. Kill switches hold messages at send time. ADR
[0010](adr/0010-messaging-and-webhooks.md).

## Contacts and CSV

```
POST …/contact-imports (raw CSV) ─▶ private storage + import_jobs (UPLOADED)
   ─▶ /preview (same row rules, first rows, writes nothing) ─▶ /start ─▶ outbox ─▶ bulk queue
         ImportRunner: chunk ─▶ savepoint per row ─▶ created | updated | skipped | failed
                       checkpoint commit per chunk (restart resumes), file deleted at the end

POST …/contact-exports ─▶ export_jobs (filter frozen) ─▶ bulk queue ─▶ CSV in storage (1 day)
   ─▶ /download-url (5-minute signed link, audited). Every cell is formula-neutralized.

POST …/contacts/{keep}/merge ─▶ move numbers, identities, tags; loser MERGED; outbox
   ─▶ messaging.move_merged_contact (default queue) moves conversations
```

Contacts never write messaging tables; the merge event lets messaging move its own rows.
ADR [0012](adr/0012-contacts-and-csv.md).

## Inbox and live updates

```
inbound message ─▶ conversation (default team) ─▶ reopen if resolved ─▶ conversation_events
agent action (status, assign, team, take over, note, reply) ─▶ row + event ─▶ commit
                                                    └─▶ after_commit: hint ─▶ Redis realtime:org:{id}

browser: POST …/inbox/stream-tickets ─▶ EventSource …/inbox/stream?ticket=…
   API: consume ticket ─▶ subscribe ─▶ pass on hints this person may see ─▶ browser refetches REST
        re-check member every 30 s (end: access_revoked); end after 15 min (end: reconnect)
```

Who sees what is one SQL condition (`InboxScope.visible()`) used by every inbox query. Hints
carry no content. ADR [0013](adr/0013-inbox-and-live-updates.md).

## Bulk messaging

```
POST …/bulk/jobs (draft, version 1) ─▶ PATCH (new version) ─▶ /activate (template + variables checked)
POST …/bulk/preview ─▶ eligibility rules, counts and samples, writes nothing
POST …/bulk/jobs/{id}/runs (expected_version, Idempotency-Key)
   ─▶ bulk_runs (PREPARING, template snapshot) + outbox ─▶ bulk queue: prepare
         freeze recipients (one row each, reason if left out) ─▶ QUEUED
   ─▶ bulk.process_batch (and beat bulk.tick every 5 s)
         check sender quality, template, pauses ─▶ auto-pause or hold
         take pending FOR UPDATE SKIP LOCKED ─▶ messaging.submit (correlation bulk:{recipient})
         ─▶ outbound queue sends ─▶ delivery read back from messages
```

A recipient row is unique per number in a run and its message has a unique correlation key, so
retries and duplicated batches never send twice. ADR [0015](adr/0015-bulk-messaging.md).

## Safe retries: API idempotency keys

Clients send `Idempotency-Key` on POSTs that create things. The first request claims the key and
stores the response. A retry with the same key and the same body gets the stored response
(`Idempotent-Replayed: true`). The same key with a different body gets `409`. ADR [0006](adr/0006-api-idempotency-keys.md).

## Celery queues

| Queue | For | Why separate |
| --- | --- | --- |
| `webhooks` | Meta webhook processing | Must keep up in real time |
| `outbound` | 1:1 agent replies | Humans are waiting |
| `bulk` | Campaign sends, contact CSV imports and exports | Huge bursts must not block the above. Separate worker in prod |
| `automation` | Rule evaluation on inbound messages, the no-reply check | Rules must not wait behind bulk work; their replies go to `outbound` |
| `notifications` | Email/in-app | |
| `default` | Everything else, event handlers | |

Task defaults: JSON only, `acks_late` + `reject_on_worker_lost` (a crashed worker's task is
redelivered), prefetch 1, time limits. `AppTask` retries **only** `TransientError`, with
backoff and jitter. A bug is not retried 5 times.

## Frontend

Next.js static export served by Caddy, so no Node server runs in production
([ADR 0007](adr/0007-static-frontend.md)). Data fetching uses TanStack Query. API types are
generated from the backend's OpenAPI schema, and CI fails if they drift.

Folders: `app/` (routes only), `features/<name>/` (API hooks + components per feature),
`components/` (shared UI), `lib/` (API client, config).

## Observability

Structured JSON logs (structlog) with `request_id`, `organization_id` and `event_id` bound
automatically. Sensitive keys (tokens, secrets, passwords, authorization) are redacted
centrally. `/health/live` checks the process. `/health/ready` checks DB + Redis.
