"""Outbox event types published by the automation module."""

from __future__ import annotations

# A rule's "notify" action. The Phase 9 notification centre subscribes; until then the
# request is recorded in the execution log and the event has no subscriber.
NOTIFICATION_REQUESTED = "automation.notification_requested"
