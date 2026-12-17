# 0001 – Modular monolith

- Status: Accepted
- Date: 2026-12-17

## Context
V1 has about ten business capabilities (identity, organizations, WhatsApp accounts, contacts,
conversations, campaigns, automation, reporting, billing hooks). It is built by a small team. Microservices
would add network calls, distributed transactions, many deploy pipelines and harder debugging
before there is any scaling need.

## Decision
One codebase, one image, one database. Business capabilities live in `app/modules/<name>`, with
a public API in `__init__.py`. Layering is enforced by import-linter, and module boundaries by
an architecture test. Modules talk to each other through public functions (sync) or
outbox events (async).

## Consequences
- Simple local development and deployment. Refactors across modules are cheap.
- Boundaries are real (CI-enforced), so a hot module (e.g. webhooks ingestion) can be extracted later.
- One bad deploy affects everything. Mitigated by tests, health checks and quick rollbacks.
