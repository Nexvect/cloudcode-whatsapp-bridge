"""Notifications module: in-app notifications, email for selected events, and preferences.

It subscribes to other modules' outbox events (see ``app.workers.event_routes``) and publishes
only ``notifications.email_requested`` (sent by its own worker task).
"""

from app.modules.notifications.events import EMAIL_REQUESTED
from app.modules.notifications.models import NotificationKind

__all__ = ["EMAIL_REQUESTED", "NotificationKind"]
