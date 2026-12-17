"""Shared Redis client (broker health checks now; caching and realtime fan-out later)."""

from __future__ import annotations

from functools import lru_cache

from redis import Redis

from app.core.config import get_settings


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(
        get_settings().redis_url.get_secret_value(),
        socket_timeout=2,
        socket_connect_timeout=2,
        health_check_interval=30,
    )
