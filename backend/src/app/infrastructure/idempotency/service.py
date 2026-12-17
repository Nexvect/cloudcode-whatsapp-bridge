"""API idempotency keys (spec section 21.8: required for high-impact create/send/run operations).

The problem: a client sends "create bulk run", the server does it, but the response is lost
(flaky mobile network). The client retries. Without protection, the run is created twice.

The fix: the client sends a unique ``Idempotency-Key`` header. The first request stores its
result under that key, in the same transaction as the business change. A retry with the same key
gets the stored result back instead of running the operation again.

Usage inside a service (one transaction):

    replay = claim(session, scope=..., key=..., fingerprint=fingerprint(payload), ttl=...)
    if replay is not None:
        return replay                      # retry: return the original result
    ... do the work ...
    complete(session, scope=..., key=..., status_code=201, body=result_json)
    session.commit()                       # work + stored result commit together
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import IdempotencyKeyReusedError, IdempotencyRequestInProgressError
from app.core.time import utcnow
from app.infrastructure.idempotency.models import IdempotencyRecord, IdempotencyStatus


@dataclass(frozen=True, slots=True)
class StoredResponse:
    status_code: int
    body: Any


def fingerprint(payload: Any) -> str:
    """Stable SHA-256 of a JSON-serialisable request payload (key order does not matter)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def claim(
    session: Session,
    *,
    scope: str,
    key: str,
    fingerprint: str,
    ttl: timedelta,
    now: datetime | None = None,
) -> StoredResponse | None:
    """Claim ``key`` for this request.

    Returns ``None`` if this is the first request with the key (go ahead and do the work), or the
    stored response if the work was already done. Raises if the key was reused for a different
    request.

    Concurrency: if two requests with the same key arrive together, the second ``INSERT`` waits on
    the unique index until the first transaction commits, then sees its completed record.
    """
    now = now or utcnow()
    session.execute(
        delete(IdempotencyRecord).where(
            IdempotencyRecord.scope == scope,
            IdempotencyRecord.key == key,
            IdempotencyRecord.expires_at <= now,
        )
    )
    inserted = session.execute(
        insert(IdempotencyRecord)
        .values(
            scope=scope,
            key=key,
            request_fingerprint=fingerprint,
            status=IdempotencyStatus.IN_PROGRESS,
            expires_at=now + ttl,
        )
        .on_conflict_do_nothing(index_elements=["scope", "key"])
        .returning(IdempotencyRecord.id)
    ).scalar_one_or_none()
    if inserted is not None:
        return None

    record = session.scalars(
        select(IdempotencyRecord).where(
            IdempotencyRecord.scope == scope, IdempotencyRecord.key == key
        )
    ).one()
    if record.request_fingerprint != fingerprint:
        raise IdempotencyKeyReusedError
    if record.status is not IdempotencyStatus.COMPLETED or record.response_status_code is None:
        raise IdempotencyRequestInProgressError
    return StoredResponse(status_code=record.response_status_code, body=record.response_body)


def complete(
    session: Session,
    *,
    scope: str,
    key: str,
    status_code: int,
    body: Any,
    now: datetime | None = None,
) -> None:
    """Store the response for ``key``. Must run in the same transaction as ``claim``."""
    record = session.scalars(
        select(IdempotencyRecord).where(
            IdempotencyRecord.scope == scope, IdempotencyRecord.key == key
        )
    ).one()
    record.status = IdempotencyStatus.COMPLETED
    record.response_status_code = status_code
    record.response_body = body
    record.completed_at = now or utcnow()
    session.flush()


def purge_expired(session: Session, *, now: datetime | None = None) -> int:
    """Delete expired records. Returns how many were removed."""
    result = session.execute(
        delete(IdempotencyRecord).where(IdempotencyRecord.expires_at <= (now or utcnow()))
    )
    return int(getattr(result, "rowcount", 0) or 0)
