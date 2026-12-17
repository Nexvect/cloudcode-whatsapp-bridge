"""Fixed-window rate limiting in Redis.

How it works, for a key such as ``login:email:<hash>`` and a 15-minute window:

    INCR  ratelimit:login:email:<hash>:<window number>   -> 1, 2, 3, ...
    EXPIRE (first hit only)                               -> the counter disappears later

If the counter goes above the limit, the caller raises ``RateLimitedError`` (HTTP 429 with a
``Retry-After`` header). Fixed windows allow a short burst at a window boundary. That is fine
for brute-force protection, where we only need to make millions of guesses impossible.
"""

from __future__ import annotations

import time
from typing import cast

from redis import Redis

from app.core.errors import RateLimitedError
from app.infrastructure.redis import get_redis


class RateLimiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    def hit(self, key: str, *, limit: int, window_seconds: int) -> None:
        """Count one attempt; raise ``RateLimitedError`` once ``limit`` is exceeded."""
        now = int(time.time())
        window = now // window_seconds
        redis_key = f"ratelimit:{key}:{window}"
        pipeline = self._redis.pipeline()
        pipeline.incr(redis_key)
        pipeline.expire(redis_key, window_seconds, nx=True)
        count = cast("int", pipeline.execute()[0])
        if count > limit:
            raise RateLimitedError(retry_after_seconds=(window + 1) * window_seconds - now)

    def reset(self, key: str, *, window_seconds: int) -> None:
        """Forget the current window's attempts (e.g. after a successful login)."""
        window = int(time.time()) // window_seconds
        self._redis.delete(f"ratelimit:{key}:{window}")


# Token bucket: ``rate`` tokens per second, at most ``rate`` stored (= 1 second of burst).
# Returns 0 when a token was taken, otherwise how many milliseconds until one is available.
# Runs as one Lua script so concurrent workers cannot both take the last token. The time comes
# from Redis itself, so workers whose clocks disagree still share one consistent bucket.
_BUCKET_LUA = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local clock = redis.call('TIME')
local now_ms = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local state = redis.call('HMGET', key, 'tokens', 'at')
local tokens = tonumber(state[1]) or rate
local at = tonumber(state[2]) or now_ms
tokens = math.min(rate, tokens + (now_ms - at) * rate / 1000)
local wait_ms = 0
if tokens >= 1 then
  tokens = tokens - 1
else
  wait_ms = math.ceil((1 - tokens) * 1000 / rate)
end
redis.call('HSET', key, 'tokens', tokens, 'at', now_ms)
redis.call('PEXPIRE', key, 60000)
return wait_ms
"""


class TokenBucket:
    """Smooth per-key throughput limit (e.g. messages per second for one sender number)."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._script = redis.register_script(_BUCKET_LUA)

    def take(self, key: str, *, per_second: int) -> float:
        """Take one token. Returns 0.0 on success, else the seconds to wait before retrying."""
        wait_ms = self._script(keys=[f"bucket:{key}"], args=[per_second])
        return int(cast("int", wait_ms)) / 1000


def get_rate_limiter() -> RateLimiter:
    return RateLimiter(get_redis())
