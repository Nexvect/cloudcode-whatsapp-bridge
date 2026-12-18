# Architecture Decision Records

Short notes explaining **why** we decided something, so nobody has to guess later.
New decision → copy the format, next number, status `Accepted`. Changing one → write a new ADR
that supersedes it. Do not rewrite history.

| # | Decision |
| --- | --- |
| [0001](0001-modular-monolith.md) | Modular monolith |
| [0002](0002-sync-sqlalchemy.md) | Synchronous SQLAlchemy |
| [0003](0003-transactional-outbox.md) | Transactional outbox + idempotent consumers |
| [0004](0004-postgres-rls-tenancy.md) | Postgres as source of truth, RLS for tenant isolation |
| [0005](0005-uuidv7-ids.md) | UUIDv7 primary keys |
| [0006](0006-api-idempotency-keys.md) | API idempotency keys |
| [0007](0007-static-frontend.md) | Static-export frontend behind Caddy |
| [0008](0008-auth-sessions-permissions.md) | Authentication, sessions and permissions |
| [0009](0009-meta-integration.md) | Meta integration and WhatsApp onboarding |
| [0010](0010-messaging-and-webhooks.md) | Messaging states, webhooks and no blind resend |
| [0011](0011-message-media.md) | Files in messages: private storage, fetched copies, short-lived links |
| [0012](0012-contacts-and-csv.md) | Contacts: phone-first records, final merges, background CSV jobs |
| [0013](0013-inbox-and-live-updates.md) | Shared inbox: visibility in queries, conversation history, live hints over SSE |
| [0014](0014-automation-rules.md) | Automation rules: fixed shapes, first match wins, one run per event |
| [0015](0015-bulk-messaging.md) | Bulk messaging: versioned jobs, frozen runs, one message per recipient |
| [0016](0016-reports-notifications-operations.md) | Reports, notifications, platform console and support access |
| [0017](0017-hardening-and-launch.md) | Hardening: route access inventory, key rotation, load command, image scans, organization status |
