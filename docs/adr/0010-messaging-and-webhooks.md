# 0010 – Messaging states, webhooks and no blind resend

- Status: Accepted
- Date: 2026-12-17

## Context
Messages must reach customers exactly once from their point of view, even when Meta retries a
webhook, a worker crashes, or the network drops mid-send. Meta answers a send with a `wamid`,
then reports progress later through status webhooks that can arrive late, twice, or out of
order. A send whose answer was lost may still have been delivered. The spec (.docx) is not in
this repository, and the exact payload shapes of some newer webhook fields are not confirmed.

## Decision

**One webhook row per change.** `POST /webhooks/meta` checks the signature over the raw body
(constant time, 401 on any mismatch), caps the body size (413), and stores one
`webhook_events` row per `entry[].changes[]` with a unique dedup key (a hash of the entry ID,
the field and the value). A repeat delivery hits `ON CONFLICT DO NOTHING`. Each new row gets an
outbox event in the same transaction, then the endpoint returns 200. No Meta calls happen in the
request. A worker on the `webhooks` queue normalizes the row and applies it. Unknown fields and
numbers we do not know are stored as `unmapped` or `unsupported`, never dropped.

**Two states per message.** `processing_state` is ours: QUEUED, SENDING, ACCEPTED_BY_META,
RETRY_WAIT, UNKNOWN_OUTCOME, REJECTED, ABANDONED. `provider_state` is Meta's: SENT, DELIVERED,
READ, FAILED. Provider state only moves forward, so READ never goes back to DELIVERED. Every
status is also kept in `message_status_events` with its own dedup key. A status for a send
whose result has not been committed yet is retried; it never creates a message.

**No blind resend.** The Graph client marks `send_message` as not idempotent. If the request
may have left (read timeout, broken connection), the client raises `MetaOutcomeUnknownError`,
which is *not* a `TransientError`, so Celery does not retry it. The message becomes
UNKNOWN_OUTCOME. Only a status webhook for that message or a person (`POST
…/messages/{id}/resolve`, audited, retry or abandon) moves it on. A connection that was refused
or never opened is safe to retry, so it becomes RETRY_WAIT with backoff. A beat sweeper moves
messages stuck in SENDING (a crashed worker) to UNKNOWN_OUTCOME and re-dispatches due ones.

**The Meta call happens outside the database transaction.** The deliverer locks the row, runs
every check, sets SENDING and commits, then calls Meta, then records the result in a new
transaction.

**Checks at send time, not only at submit time.** Kill switches (platform, organization,
number), the sender number's state, the customer-service window and the template are checked
again immediately before the Meta call. A paused message is held, not failed, and checked again
later.

**The customer-service window lives on the conversation** (one conversation per sender number
and customer identity), updated by inbound messages.

**Rate limiting** is a Redis token bucket per sender number using Redis's own clock, so workers
with drifting clocks share one limit. A number's recorded ceiling, such as the Coexistence 20
messages a second, lowers the bucket's rate for that number.

**Correlation keys.** The API's `Idempotency-Key` header becomes the message's correlation key.
A repeat with the same body returns the first message; a different body gets 409.

## Consequences
- A lost answer never sends a second copy; the price is that some messages wait for a person.
- Echo and history messages from Coexistence are stored as ACCEPTED_BY_META and never sent.
- **Unverified until we test against real Meta:** the field names for business-scoped user IDs
  (BSUID), Coexistence echo and history payloads, and the phone quality webhook. The normalizer
  keeps them in one place so a fix touches one file.
- Customers known only by a BSUID cannot be messaged yet (422 `recipient_has_no_phone_number`).
- Media (Phase 4b) and the connection test message are not built yet.
