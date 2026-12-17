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


def get_rate_limiter() -> RateLimiter:
    return RateLimiter(get_redis())
