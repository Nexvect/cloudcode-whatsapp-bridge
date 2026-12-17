# 0006 – API idempotency keys

- Status: Accepted
- Date: 2026-12-17

## Context
Networks fail after the server has done the work but before the client sees the response.
A client that retries "send campaign" could message 50,000 people twice.

## Decision
POST endpoints that create things accept an `Idempotency-Key` header. Inside the business
transaction the server claims `(scope, key)` with a fingerprint (SHA-256) of the request.
On success it stores the response:
- same key + same request → the stored response is replayed (`Idempotent-Replayed: true`);
- same key + different request → `409 IDEMPOTENCY_KEY_REUSED`;
- same key while the first is still running → `409 IDEMPOTENCY_REQUEST_IN_PROGRESS`.
Records expire after `IDEMPOTENCY_KEY_TTL_HOURS` and are purged hourly.

## Consequences
- Retries are safe for clients and for our own frontend.
- The claim is in the same transaction as the work, so a rollback releases the key.
