"""A small distributed lock on Redis: "only one worker does this job at a time".

``SET key <random> NX EX ttl`` creates the key only if it does not exist, with an expiry, so a
crashed worker cannot hold the lock forever. Release deletes the key only if it still holds
OUR random value (a Lua script makes check-and-delete atomic), so a slow worker whose lock
already expired cannot delete the lock another worker now holds.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager

from redis import Redis

_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""


@contextmanager
def redis_lock(redis: Redis, key: str, *, ttl_seconds: int) -> Iterator[bool]:
    value = secrets.token_hex(16)
    acquired = bool(redis.set(key, value, nx=True, ex=ttl_seconds))
    try:
        yield acquired
    finally:
        if acquired:
            redis.eval(_RELEASE, 1, key, value)
