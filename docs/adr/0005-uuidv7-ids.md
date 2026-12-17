# 0005 – UUIDv7 primary keys

- Status: Accepted
- Date: 2026-12-17

## Context
Sequential integer IDs leak business volume (`/contacts/1042`) and make tenant enumeration
easier. Random UUIDv4 scatters inserts across the B-tree index, which slows big tables.

## Decision
Use UUIDv7, generated in the application (`app.core.ids.new_id()`). The first 48 bits are a
millisecond timestamp, so the IDs sort by creation time. The rest is random.

## Consequences
- IDs are not guessable, and are known before insert (useful for outbox events and idempotency).
- Insert locality stays close to sequential IDs. Keyset pagination can order by `id`.
- IDs reveal their creation time. Acceptable.
