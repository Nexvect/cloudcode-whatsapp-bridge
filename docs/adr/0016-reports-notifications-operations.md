# 0016. Reports, notifications and platform operations

Status: accepted (Phase 9)

## Context

Phase 9 has to let organization admins see how things are going, tell people when something
needs them, and let platform staff find and fix problems without touching the database. The
spec (sections 17, 18 and 24) names the features but leaves most limits and defaults open.

## Decisions

### Reports are plain SQL over the tables we already have

- `modules/reports` only builds periods and calls report functions that each owning module
  exposes (`messaging.reports`, `bulk.reports`, `automation.reports`). No module reads another
  module's tables.
- A period is whole days in the organization's time zone, at most `REPORTS_MAX_RANGE_DAYS`
  (92). An unknown time zone falls back to UTC.
- First response is the first inbox reply by a person (not automation, not bulk) after the
  conversation opened. Resolution time is from opening to resolution. A reopen is a
  `reopened` conversation event in the period.
- New indexes cover the period filters (including a BRIN index on `messages.created_at`).
  `daily_report_summaries` is not built: the queries are fast enough on indexed tables, and a
  summary table can be added later without changing the API.

### Notifications are rows plus an optional email

- One `notifications` row per person. Events that create them come through the outbox, so
  each event notifies once even if the consumer runs twice.
- Kinds: conversation assigned (to the assignee, never to yourself), automation "notify"
  action (the people and teams the rule names), bulk run paused itself (people with
  `bulk.manage`), WhatsApp connection needs attention (people with `meta_accounts.manage`).
- `notification_preferences` holds one row per person and kind for in-app and email. With no
  row, in-app is on and email is on only for the two kinds that stop sending.
- Email goes out as its own outbox event (`notification.email_requested`) through the existing
  email provider, so a slow mail server never holds up the notification.
- The bell polls the unread count every 60 seconds. While the inbox's live connection is open
  it also refreshes on a personal hint, which reaches only that person.

### Platform console

- New platform permissions: `platform.operations.read`, `platform.operations.manage`,
  `platform.audit.read` and `platform.support_access`. Admin Support gets read, audit and
  support access; only Super Admin can replay events, reprocess webhooks or pause numbers.
- Dead outbox events and webhooks are listed **without payloads**: those can hold encrypted
  tokens and customer messages. Replay resets the event to pending; consumers are already
  idempotent, so a replay never repeats work that finished.
- The per-number kill switch is the existing pause flag, now reachable from the console, with
  a reason that goes to the audit log.
- Audit search across organizations, and CSV export (`AUDIT_EXPORT_MAX_ROWS`, 10,000). Cells
  that start with `=`, `+`, `-` or `@` are prefixed so spreadsheets do not run them. Each
  export is itself audited.

### Support access is read-only, time-bound and visible to the customer

- Platform staff with `platform.support_access` open a grant for one organization with a
  reason (10 to 500 characters) for 5 minutes up to `SUPPORT_ACCESS_MAX_MINUTES` (240,
  default 60). One open grant per person per organization.
- While a grant is open, that person acts as a member with read permissions only, and only on
  `GET`/`HEAD` requests. Anything else gets the same 404 a stranger gets.
- Opening and ending a grant are audited in the customer's own audit log. Members with
  `audit.read` see the grants; admins (`organization.update`) can end one early.

### Metrics and error monitoring without new dependencies

- `GET /metrics` serves a hand-written Prometheus text page: queue depth, outbox and webhook
  lag, dead events, recent outbound outcomes, active bulk runs, kill switches. It is off
  unless `METRICS_TOKEN` is set, needs that token as a Bearer token, and answers 404
  otherwise. Caddy does not route it. Alert rules are in `deploy/prometheus/alerts.yml`.
- Error monitoring starts only when `ERROR_MONITORING_DSN` is set **and** `sentry_sdk` is
  installed. It is not added to the lock file: installing it is the operator's choice. It
  sends no request bodies and no personal data.

## Consequences

- Reports stay correct as data changes, at the cost of running queries on demand. If they
  become slow, a summary table can be filled by a nightly task behind the same API.
- No payload is ever visible in the console. Diagnosing a dead event uses its type, error and
  request id with the logs.
- Meta `account_update` webhooks (bans, restrictions) are still stored as unsupported; acting
  on them is left for later.
