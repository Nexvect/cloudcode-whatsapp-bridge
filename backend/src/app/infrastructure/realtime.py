"""Real-time hints for the dashboard: Redis pub/sub fan-out, delivered as Server-Sent Events.

A hint says only "something about X changed" (``{id, type, entity_id, ts}``). It never carries
content: the browser refetches through the REST API, which applies every permission check. So a
lost hint costs a short delay, never wrong data, and the stream needs no delivery guarantees.

How a hint travels::

    service changes rows ─▶ queue_hint(session, ...)        (kept in session.info)
    session.commit()     ─▶ after_commit listener publishes to Redis channel realtime:org:<id>
    GET …/stream         ─▶ RealtimeStream subscribes, filters each hint for THIS person,
                            and writes ``event: hint`` lines to the open HTTP response

Hints are published only after the transaction commits, so a browser never refetches before the
change is visible. Publishing is best effort: if Redis is down the change is still saved and
the browser catches up on its next refetch.

Stream tickets: an ``EventSource`` cannot send an ``Authorization`` header, so a signed-in
caller first asks for a ticket (random, single use, a few seconds long, stored hashed in Redis)
and opens the stream with it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.time import utcnow

logger = get_logger(__name__)

_PENDING_KEY = "realtime_hints"
_TICKET_PREFIX = "realtime:ticket:"


def channel_for(organization_id: UUID) -> str:
    return f"realtime:org:{organization_id}"


@dataclass(frozen=True, slots=True)
class Hint:
    """One change notice. ``team_ids``, ``user_ids`` and ``team_wide`` say who may be told
    (the stream filters on them); they never reach the browser."""

    organization_id: UUID
    type: str
    entity_id: UUID
    team_ids: frozenset[UUID] = field(default_factory=frozenset)
    user_ids: frozenset[UUID] = field(default_factory=frozenset)
    team_wide: bool = False  # every member of ``team_ids`` may be told, not only managers
    personal: bool = False  # only the people in ``user_ids`` may be told (e.g. notifications)

    def to_wire(self) -> str:
        return json.dumps(
            {
                "id": str(new_id()),
                "type": self.type,
                "entity_id": str(self.entity_id),
                "ts": utcnow().isoformat(),
                "team_ids": sorted(str(team) for team in self.team_ids),
                "user_ids": sorted(str(user) for user in self.user_ids),
                "team_wide": self.team_wide,
                "personal": self.personal,
            },
            separators=(",", ":"),
        )


class HintPublisher(Protocol):
    def publish(self, channel: str, message: str) -> object: ...


_publisher_factory: Callable[[], HintPublisher] | None = None


def set_publisher_factory(factory: Callable[[], HintPublisher] | None) -> None:
    """Choose where hints go (tests capture them). None = the shared Redis client."""
    global _publisher_factory  # noqa: PLW0603  # process-wide wiring, set once at startup/tests
    _publisher_factory = factory


def _publisher() -> HintPublisher:
    if _publisher_factory is not None:
        return _publisher_factory()
    from app.infrastructure.redis import get_redis  # noqa: PLC0415  # avoid import at load

    return get_redis()


def queue_hint(session: Session, hint: Hint) -> None:
    """Publish ``hint`` once the session's current transaction commits."""
    pending: list[Hint] = session.info.setdefault(_PENDING_KEY, [])
    if hint not in pending:
        pending.append(hint)


def publish_now(hints: Iterable[Hint]) -> None:
    publisher = _publisher()
    for hint in hints:
        try:
            publisher.publish(channel_for(hint.organization_id), hint.to_wire())
        except (RedisError, OSError) as exc:
            logger.warning("realtime.publish_failed", hint_type=hint.type, error=type(exc).__name__)


@event.listens_for(Session, "after_commit")
def _publish_after_commit(session: Session) -> None:
    hints = session.info.pop(_PENDING_KEY, None)
    if hints:
        publish_now(hints)


@event.listens_for(Session, "after_rollback")
def _drop_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KEY, None)  # the change never happened


# --- stream tickets ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StreamTicket:
    ticket: str
    ttl_seconds: int


def _ticket_key(ticket: str) -> str:
    return _TICKET_PREFIX + hashlib.sha256(ticket.encode()).hexdigest()


def issue_ticket(redis: Redis, claims: dict[str, str], *, ttl_seconds: int) -> StreamTicket:
    ticket = secrets.token_urlsafe(32)
    redis.set(_ticket_key(ticket), json.dumps(claims), ex=ttl_seconds)
    return StreamTicket(ticket=ticket, ttl_seconds=ttl_seconds)


def consume_ticket(redis: Redis, ticket: str) -> dict[str, str] | None:
    """Return the ticket's claims and delete it (single use), or None if unknown/expired."""
    if not ticket or len(ticket) > 128:  # noqa: PLR2004  # generous bound on token_urlsafe(32)
        return None
    raw = redis.getdel(_ticket_key(ticket))
    if raw is None:
        return None
    try:
        claims = json.loads(raw)
    except ValueError:
        return None
    return claims if isinstance(claims, dict) else None


# --- the stream ----------------------------------------------------------------------------------


class HintSource(Protocol):
    """An open subscription. ``next_hint`` waits up to ``timeout`` seconds and returns the raw
    published message, or None."""

    async def next_hint(self, timeout: float) -> str | None: ...

    async def close(self) -> None: ...


class RedisHintSource:
    def __init__(self, redis_url: str, channel: str) -> None:
        from redis.asyncio import Redis as AsyncRedis  # noqa: PLC0415  # only streams need it

        self._client = AsyncRedis.from_url(redis_url, socket_connect_timeout=2)
        self._pubsub = self._client.pubsub(ignore_subscribe_messages=True)
        self._channel = channel

    async def open(self) -> RedisHintSource:
        await self._pubsub.subscribe(self._channel)
        return self

    async def next_hint(self, timeout: float) -> str | None:
        message = await self._pubsub.get_message(timeout=timeout)
        if message is None or message.get("type") != "message":
            return None
        data = message.get("data")
        return data.decode() if isinstance(data, bytes) else str(data)

    async def close(self) -> None:
        try:
            await self._pubsub.aclose()
        finally:
            await self._client.aclose()


@dataclass(frozen=True, slots=True)
class StreamTimings:
    max_seconds: float
    heartbeat_seconds: float
    recheck_seconds: float
    poll_seconds: float = 1.0


def sse(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def run_stream(
    source: HintSource,
    *,
    may_see: Callable[[dict[str, Any]], bool],
    still_allowed: Callable[[], Awaitable[bool]],
    is_disconnected: Callable[[], Awaitable[bool]],
    timings: StreamTimings,
    clock: Callable[[], float] = time.monotonic,
) -> AsyncIterator[str]:
    """Yield Server-Sent Events until the time limit, a disconnect, or lost access.

    ``may_see`` decides per hint (from its team and user IDs) whether this person is told;
    ``still_allowed`` re-checks membership and sign-in every ``recheck_seconds``.
    The stream always ends with ``event: end`` and a reason, so the browser knows whether to
    reconnect (``reconnect``) or stop (``access_revoked``).
    """
    start = clock()
    next_ping = start + timings.heartbeat_seconds
    next_check = start + timings.recheck_seconds
    reason = "reconnect"
    try:
        yield "retry: 3000\n\n"
        yield sse("ready", {})
        while clock() - start < timings.max_seconds:
            if await is_disconnected():
                return
            raw = await source.next_hint(timings.poll_seconds)
            if raw is not None:
                hint = _parse(raw)
                if hint is not None and may_see(hint):
                    yield sse(
                        "hint",
                        {
                            key: hint[key]
                            for key in ("id", "type", "entity_id", "ts")
                            if key in hint
                        },
                    )
            now = clock()
            if now >= next_check:
                next_check = now + timings.recheck_seconds
                if not await still_allowed():
                    reason = "access_revoked"
                    break
            if now >= next_ping:
                next_ping = now + timings.heartbeat_seconds
                yield ": ping\n\n"  # keeps proxies from closing an idle connection
        yield sse("end", {"reason": reason})
    finally:
        await asyncio.shield(source.close())


def _parse(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) and "type" in value else None
