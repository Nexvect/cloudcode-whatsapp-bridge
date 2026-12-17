"""Which Celery task(s) handle which outbox event type.

One event can have several subscribers (e.g. later, ``conversation.message_received`` may go to
both automation and notifications). Adding a subscriber = adding a line here.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.organizations import ORGANIZATION_CREATED
from app.modules.organizations.tasks import HANDLE_ORGANIZATION_CREATED
from app.workers.queues import QueueName


@dataclass(frozen=True, slots=True)
class EventRoute:
    task_name: str
    queue: QueueName


EVENT_ROUTES: dict[str, tuple[EventRoute, ...]] = {
    ORGANIZATION_CREATED: (EventRoute(HANDLE_ORGANIZATION_CREATED, QueueName.DEFAULT),),
}
