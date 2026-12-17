"""Time helpers. All timestamps in this system are timezone-aware UTC."""

from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    """Current time as an aware UTC datetime. Never use naive ``datetime.now()``."""
    return datetime.now(UTC)
