"""Base class for every Celery task in the application.

Gives each task, for free:

* logging context: task name, task ID, and the request ID that originally caused the work
  (so one request can be followed from the API log line to the worker log line);
* a standard retry policy: only ``TransientError`` is retried, with exponential backoff and
  jitter, a bounded number of times (spec section 10.6: never retry permanent failures).

Tasks receive IDs and event envelopes (JSON), never ORM objects: the database is the truth and
the task must load fresh state, because the data may have changed since the task was queued.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog
from celery import Task

from app.core.context import bound_context
from app.core.errors import TransientError


def _context_from_envelope(kwargs: dict[str, Any]) -> tuple[str | None, UUID | None]:
    envelope = kwargs.get("envelope")
    if not isinstance(envelope, dict):
        return None, None
    request_id = envelope.get("request_id")
    organization_id = envelope.get("organization_id")
    return (
        request_id if isinstance(request_id, str) else None,
        UUID(organization_id) if isinstance(organization_id, str) else None,
    )


class AppTask(Task):  # type: ignore[type-arg]  # Celery's generic parameters vary per task
    abstract = True

    autoretry_for = (TransientError,)
    retry_backoff = True
    retry_backoff_max = 600
    retry_jitter = True
    max_retries = 5

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        request_id, organization_id = _context_from_envelope(kwargs)
        with (
            bound_context(request_id=request_id, organization_id=organization_id),
            structlog.contextvars.bound_contextvars(task_name=self.name, task_id=self.request.id),
        ):
            return super().__call__(*args, **kwargs)
