"""The live stream's loop, without Redis or HTTP: filtering, heartbeats, re-checks, endings."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import uuid4

from app.infrastructure import realtime
from app.modules.messaging.inbox import InboxScope


class FakeSource:
    def __init__(self, messages: list[str | None]) -> None:
        self.messages = messages
        self.closed = False

    async def next_hint(self, timeout: float) -> str | None:
        return self.messages.pop(0) if self.messages else None

    async def close(self) -> None:
        self.closed = True


class Clock:
    """Each look at the clock moves time on by one second."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 1.0
        return self.now


def run(source: FakeSource, *, allowed: bool = True, **timings: float) -> list[str]:
    async def still_allowed() -> bool:
        return allowed

    async def connected() -> bool:
        return False

    async def collect() -> list[str]:
        return [
            chunk
            async for chunk in realtime.run_stream(
                source,
                may_see=lambda hint: hint["type"] != "hidden",
                still_allowed=still_allowed,
                is_disconnected=connected,
                timings=realtime.StreamTimings(
                    max_seconds=timings.get("max_seconds", 10),
                    heartbeat_seconds=timings.get("heartbeat_seconds", 100),
                    recheck_seconds=timings.get("recheck_seconds", 100),
                ),
                clock=Clock(),
            )
        ]

    return asyncio.run(collect())


def hint(kind: str) -> str:
    return json.dumps(
        {"id": "1", "type": kind, "entity_id": "2", "ts": "t", "team_ids": ["x"], "user_ids": []}
    )


def test_filters_and_strips_routing_fields() -> None:
    source = FakeSource([hint("conversation.message"), hint("hidden"), "not json"])
    chunks = run(source)
    assert chunks[0] == "retry: 3000\n\n"
    assert chunks[1].startswith("event: ready")
    hints = [c for c in chunks if c.startswith("event: hint")]
    assert len(hints) == 1
    data: dict[str, Any] = json.loads(hints[0].split("data: ", 1)[1])
    assert data == {"id": "1", "type": "conversation.message", "entity_id": "2", "ts": "t"}
    assert chunks[-1] == 'event: end\ndata: {"reason":"reconnect"}\n\n'
    assert source.closed


def test_heartbeats_keep_the_connection_alive() -> None:
    chunks = run(FakeSource([]), heartbeat_seconds=2)
    assert ": ping\n\n" in chunks


def test_lost_access_ends_the_stream() -> None:
    source = FakeSource([None] * 20)
    chunks = run(source, allowed=False, recheck_seconds=2)
    assert chunks[-1] == 'event: end\ndata: {"reason":"access_revoked"}\n\n'
    assert source.closed


def _scope(**kwargs: Any) -> InboxScope:
    values: dict[str, Any] = {
        "organization_id": uuid4(),
        "user_id": uuid4(),
        "sees_all": False,
        "member_team_ids": frozenset(),
        "managed_team_ids": frozenset(),
    }
    values.update(kwargs)
    return InboxScope(**values)


def test_who_is_told_about_a_hint() -> None:
    team, other = uuid4(), uuid4()
    member = _scope(member_team_ids=frozenset({team}))
    manager = _scope(member_team_ids=frozenset({team}), managed_team_ids=frozenset({team}))
    admin = _scope(sees_all=True)
    queue = {"team_ids": [str(team)], "user_ids": [], "team_wide": True}
    someone_elses = {"team_ids": [str(team)], "user_ids": [str(uuid4())], "team_wide": False}
    mine = {"team_ids": [str(team)], "user_ids": [str(member.user_id)], "team_wide": False}
    elsewhere = {"team_ids": [str(other)], "user_ids": [], "team_wide": True}

    assert member.may_see_hint(queue)
    assert not member.may_see_hint(someone_elses)
    assert member.may_see_hint(mine)
    assert not member.may_see_hint(elsewhere)
    assert manager.may_see_hint(someone_elses)
    assert admin.may_see_hint(elsewhere)
    assert not member.may_see_hint({"team_ids": ["not-a-uuid"], "team_wide": True})


def test_personal_hints_reach_only_their_person() -> None:
    team = uuid4()
    member = _scope(member_team_ids=frozenset({team}))
    admin = _scope(sees_all=True)
    personal = {"personal": True, "team_ids": [], "user_ids": [str(member.user_id)]}
    assert member.may_see_hint(personal)
    assert not admin.may_see_hint(personal)  # an admin sees every conversation, not every bell
