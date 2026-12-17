"""Identifier generation.

We use UUID version 7 (RFC 9562) for primary keys:

* not guessable like 1, 2, 3 (helps against ID enumeration), and
* time-ordered, so new rows land at the end of the B-tree index (fast inserts) and
  "ORDER BY id" is roughly "ORDER BY creation time" (useful for cursor pagination).

Python 3.14 adds ``uuid.uuid7``; on 3.13 we implement it here (it is small and well specified).
"""

from __future__ import annotations

import secrets
import threading
import time
from uuid import UUID

_lock = threading.Lock()
_last_timestamp_ms = 0
_sequence = 0
_SEQUENCE_BITS = 12
_SEQUENCE_MAX = (1 << _SEQUENCE_BITS) - 1


def new_id() -> UUID:
    """Return a new, monotonically increasing UUIDv7 (within this process)."""
    global _last_timestamp_ms, _sequence  # noqa: PLW0603  # tiny, lock-protected generator state

    with _lock:
        timestamp_ms = time.time_ns() // 1_000_000
        if timestamp_ms > _last_timestamp_ms:
            _last_timestamp_ms = timestamp_ms
            _sequence = secrets.randbits(_SEQUENCE_BITS - 1)  # random start, leaves headroom
        else:
            # Same millisecond (or clock went backwards): keep ordering with a counter.
            _sequence += 1
            if _sequence > _SEQUENCE_MAX:
                _last_timestamp_ms += 1
                _sequence = 0
            timestamp_ms = _last_timestamp_ms
        sequence = _sequence

    value = (timestamp_ms & ((1 << 48) - 1)) << 80  # 48-bit unix timestamp in ms
    value |= 0x7 << 76  # version 7
    value |= sequence << 64  # 12-bit counter ("rand_a")
    value |= 0b10 << 62  # RFC 9562 variant
    value |= secrets.randbits(62)  # 62 random bits ("rand_b")
    return UUID(int=value)
