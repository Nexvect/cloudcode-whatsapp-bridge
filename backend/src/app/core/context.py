"""Per-request / per-task context (request ID, tenant).

``contextvars`` give every request (or Celery task) its own copy of these values, even when many
run concurrently. structlog reads them automatically, so every log line carries the request ID.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import structlog

from app.core.ids import new_id

# Inbound IDs are echoed into logs and headers: restrict them to a safe charset and length so a
# client cannot inject newlines or huge values into our logs (log injection).
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,128}$")


def generate_request_id() -> str:
    return f"req_{new_id().hex}"


def is_valid_request_id(value: str) -> bool:
    return bool(_REQUEST_ID_PATTERN.fullmatch(value))


def get_request_id() -> str | None:
    value = structlog.contextvars.get_contextvars().get("request_id")
    return value if isinstance(value, str) else None


@contextmanager
def bound_context(
    *, request_id: str | None = None, organization_id: UUID | None = None
) -> Iterator[None]:
    """Bind context for the duration of a block, then restore the previous values."""
    values: dict[str, str] = {}
    if request_id is not None:
        values["request_id"] = request_id
    if organization_id is not None:
        values["organization_id"] = str(organization_id)
    with structlog.contextvars.bound_contextvars(**values):
        yield
