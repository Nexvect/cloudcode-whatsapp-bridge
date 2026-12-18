"""Outbox event types published by the bulk module."""

from __future__ import annotations

# A run was created; the bulk worker freezes its recipients (``tasks.prepare_run_task``).
RUN_CREATED = "bulk.run_created"

# A run paused itself (sender quality dropped, template changed, sender gone). The Phase 9
# notification centre subscribes; until then the pause is in the run's event log and the
# event has no subscriber.
RUN_AUTO_PAUSED = "bulk.run_auto_paused"
