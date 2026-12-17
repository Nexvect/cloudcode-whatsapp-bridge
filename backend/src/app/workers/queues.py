"""Queue names. Separate queues keep slow work (bulk) from delaying urgent work (replies).

Each queue can get its own worker process (spec section 4.2), e.g.
``celery -A app.workers.celery_app worker -Q bulk``.
"""

from __future__ import annotations

from enum import StrEnum


class QueueName(StrEnum):
    DEFAULT = "default"  # outbox relay, maintenance, light event handlers
    WEBHOOKS = "webhooks"  # normalize inbound Meta events
    OUTBOUND = "outbound"  # single messages: agent replies, automation replies
    MEDIA = "media"  # downloading received files from Meta (slow, large)
    BULK = "bulk"  # bulk messaging runs
    AUTOMATION = "automation"  # rule evaluation
    NOTIFICATIONS = "notifications"  # in-app and email notifications
