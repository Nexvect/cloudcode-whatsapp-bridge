# 0009 – Meta integration and WhatsApp onboarding

- Status: Accepted
- Date: 2026-12-17

## Context
Clients connect their own WhatsApp Business accounts through Meta's Embedded Signup. The
onboarding takes several Graph API calls, and any of them can fail, time out or be rate
limited. Tokens give full control of a client's WhatsApp account. We also have to build and
test all of this before the Meta app is approved and before real credentials exist.

## Decision

**One Graph client** (`infrastructure/meta`). It owns the API version, timeouts, the
`appsecret_proof` and the error mapping. Callers get `MetaApiError` with a kind (AUTH,
PERMISSION, RATE_LIMITED, TRANSIENT, INVALID, UNKNOWN) and a message that is safe to show
to users. Meta's raw error is kept only in `.diagnostic` for logs. Only GET requests are
retried inline. A failed POST raises `MetaTransientError`, and Celery retries the whole step,
because the step knows whether the POST already took effect. Pagination uses cursors on our
own base URL; we never follow the `paging.next` URL that Meta returns.

**Fake Meta for development and tests.** `FakeMeta` is an `httpx.MockTransport` that answers
like the Graph API and checks `appsecret_proof`. `META_CLIENT_MODE=fake` selects it. Settings
refuse fake mode outside `local`/`test`. Scenario codes (`fake-standard-…`, `fake-coex-…`,
`fake-noscope-…`, `fake-badcode-…`) drive every path from the dashboard.

**State machine** (`whatsapp_accounts/state_machine.py`, spec §7.6). All state changes go
through `lifecycle.move_to`. It rejects illegal transitions, stores error details and writes
an audit event. Each state has a "next action" text for the dashboard.

**Pipeline in workers, not in the request.** `POST …/complete` only stores the encrypted code
and an outbox event, then returns 202. `OnboardingPipeline.advance()` runs in Celery, one step
at a time (exchange code → discover assets → subscribe webhooks → prepare numbers → validate),
and commits after each step. A retry resumes from the stored state. A Redis lock stops two
workers from running the same connection at once. (An advisory lock does not survive the
commits in between, because the pooled connection is returned to the pool.)

**Token vault.** Tokens and registration PINs are stored as Fernet ciphertext only. No API
schema has a token field; a test checks this. Disconnect shreds the ciphertext.

**Coexistence.** Numbers already used in the WhatsApp Business app skip registration. The
pipeline starts `smb_app_state_sync`, then `history`, records the 20 messages/second cap and
a 24-hour sync deadline.

**One active organization per WABA and per phone number**, enforced by partial unique indexes.

## Consequences
- Every flow is testable without network access or Meta approval.
- Real Meta needs only configuration: App ID, App Secret, Embedded Signup configuration ID,
  `META_CLIENT_MODE=graph`.
- **Unverified until we test against real Meta:** the exact Embedded Signup v5 `extras`, the
  exact message payload fields, and the timing of Coexistence sync webhooks. Phase 4 webhooks
  will complete the SYNCING state; for now it advances after the sync request succeeds.
- The connection test message (spec §7.2 step 14) is moved to Phase 4, which builds the
  sending path.
