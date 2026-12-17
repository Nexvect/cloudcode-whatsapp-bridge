# 0003 – Transactional outbox and idempotent consumers

- Status: Accepted
- Date: 2026-12-17

## Context
Most actions cause follow-up work (send a message, update a campaign counter, notify an agent).
Publishing to Redis directly after commit loses events if the process dies in between. Publishing
before commit can announce data that was rolled back.

## Decision
- Services write an `outbox_events` row in the **same transaction** as the business change.
- A relay task (Celery beat, every few seconds) claims due rows with `FOR UPDATE SKIP LOCKED`,
  publishes them to the routed Celery task, and marks them `published`. Failures back off
  exponentially (capped). After `OUTBOX_MAX_ATTEMPTS` they become `dead`, for investigation.
- Consumers record `(event_id, handler)` in `processed_events` inside their own transaction, and
  skip duplicates (`ON CONFLICT DO NOTHING`).

## Consequences
- No lost events, and no "ghost" events for rolled-back data.
- At-least-once delivery, so **every handler must be idempotent**.
- A few seconds of latency. Acceptable, because user-facing replies are queued anyway.
- The outbox table needs cleanup of old published rows (a future maintenance task).
