"""Audit events as CSV (for export downloads)."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable

from app.infrastructure.audit.models import AuditEvent

COLUMNS = (
    "id",
    "occurred_at",
    "organization_id",
    "actor_type",
    "actor_user_id",
    "action",
    "entity_type",
    "entity_id",
    "summary",
    "ip_address",
    "request_id",
)

# A cell starting with one of these is treated as a formula by spreadsheet apps.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: object) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


def audit_events_csv(events: Iterable[AuditEvent]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS)
    for event in events:
        writer.writerow(
            [
                _cell(event.id),
                _cell(event.occurred_at.isoformat()),
                _cell(event.organization_id),
                _cell(event.actor_type.value),
                _cell(event.actor_user_id),
                _cell(event.action),
                _cell(event.entity_type),
                _cell(event.entity_id),
                _cell(json.dumps(event.summary, sort_keys=True, default=str)),
                _cell(event.ip_address),
                _cell(event.request_id),
            ]
        )
    return buffer.getvalue()
