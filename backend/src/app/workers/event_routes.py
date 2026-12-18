"""Which Celery task(s) handle which outbox event type.

One event can have several subscribers (e.g. later, ``conversation.message_received`` may go to
both automation and notifications). Adding a subscriber = adding a line here.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.automation import NOTIFICATION_REQUESTED
from app.modules.automation.tasks import RUN_MESSAGE_RULES
from app.modules.bulk import RUN_AUTO_PAUSED, RUN_CREATED
from app.modules.bulk.tasks import PREPARE_RUN_CREATED
from app.modules.contacts import CONTACTS_MERGED, EXPORT_REQUESTED, IMPORT_QUEUED
from app.modules.contacts.tasks import RUN_EXPORT_REQUESTED, RUN_IMPORT_QUEUED
from app.modules.identity import INVITATION_CREATED, PASSWORD_RESET_REQUESTED
from app.modules.identity.emails import SEND_INVITATION_EMAIL, SEND_PASSWORD_RESET_EMAIL
from app.modules.messaging import (
    CONVERSATION_ASSIGNED,
    MEDIA_DOWNLOAD_REQUESTED,
    MESSAGE_RECEIVED,
    OUTBOUND_QUEUED,
)
from app.modules.messaging.tasks import DELIVER_QUEUED, FETCH_MEDIA_REQUESTED, MOVE_MERGED_CONTACT
from app.modules.notifications import EMAIL_REQUESTED as NOTIFICATION_EMAIL_REQUESTED
from app.modules.notifications.consumers import (
    ON_AUTOMATION_NOTIFY,
    ON_BULK_RUN_AUTO_PAUSED,
    ON_CONNECTION_NEEDS_ATTENTION,
    ON_CONVERSATION_ASSIGNED,
    SEND_NOTIFICATION_EMAIL,
)
from app.modules.organizations import ORGANIZATION_CREATED
from app.modules.organizations.tasks import HANDLE_ORGANIZATION_CREATED
from app.modules.webhooks import WEBHOOK_RECEIVED
from app.modules.webhooks.tasks import PROCESS_WEBHOOK_EVENT
from app.modules.whatsapp_accounts import (
    CONNECTION_DISCONNECTED,
    CONNECTION_NEEDS_ATTENTION,
    CONNECTION_REVALIDATION_REQUESTED,
    ONBOARDING_CODE_RECEIVED,
    TEMPLATE_SYNC_REQUESTED,
)
from app.modules.whatsapp_accounts.tasks import (
    CLEANUP_DISCONNECTED,
    RUN_ONBOARDING,
    SYNC_TEMPLATES,
)
from app.workers.queues import QueueName


@dataclass(frozen=True, slots=True)
class EventRoute:
    task_name: str
    queue: QueueName


EVENT_ROUTES: dict[str, tuple[EventRoute, ...]] = {
    ORGANIZATION_CREATED: (EventRoute(HANDLE_ORGANIZATION_CREATED, QueueName.DEFAULT),),
    INVITATION_CREATED: (EventRoute(SEND_INVITATION_EMAIL, QueueName.NOTIFICATIONS),),
    PASSWORD_RESET_REQUESTED: (EventRoute(SEND_PASSWORD_RESET_EMAIL, QueueName.NOTIFICATIONS),),
    ONBOARDING_CODE_RECEIVED: (EventRoute(RUN_ONBOARDING, QueueName.DEFAULT),),
    CONNECTION_REVALIDATION_REQUESTED: (EventRoute(RUN_ONBOARDING, QueueName.DEFAULT),),
    CONNECTION_DISCONNECTED: (EventRoute(CLEANUP_DISCONNECTED, QueueName.DEFAULT),),
    TEMPLATE_SYNC_REQUESTED: (EventRoute(SYNC_TEMPLATES, QueueName.DEFAULT),),
    WEBHOOK_RECEIVED: (EventRoute(PROCESS_WEBHOOK_EVENT, QueueName.WEBHOOKS),),
    OUTBOUND_QUEUED: (EventRoute(DELIVER_QUEUED, QueueName.OUTBOUND),),
    MEDIA_DOWNLOAD_REQUESTED: (EventRoute(FETCH_MEDIA_REQUESTED, QueueName.MEDIA),),
    IMPORT_QUEUED: (EventRoute(RUN_IMPORT_QUEUED, QueueName.BULK),),
    EXPORT_REQUESTED: (EventRoute(RUN_EXPORT_REQUESTED, QueueName.BULK),),
    CONTACTS_MERGED: (EventRoute(MOVE_MERGED_CONTACT, QueueName.DEFAULT),),
    MESSAGE_RECEIVED: (EventRoute(RUN_MESSAGE_RULES, QueueName.AUTOMATION),),
    NOTIFICATION_REQUESTED: (EventRoute(ON_AUTOMATION_NOTIFY, QueueName.NOTIFICATIONS),),
    RUN_CREATED: (EventRoute(PREPARE_RUN_CREATED, QueueName.BULK),),
    RUN_AUTO_PAUSED: (EventRoute(ON_BULK_RUN_AUTO_PAUSED, QueueName.NOTIFICATIONS),),
    CONVERSATION_ASSIGNED: (EventRoute(ON_CONVERSATION_ASSIGNED, QueueName.NOTIFICATIONS),),
    CONNECTION_NEEDS_ATTENTION: (
        EventRoute(ON_CONNECTION_NEEDS_ATTENTION, QueueName.NOTIFICATIONS),
    ),
    NOTIFICATION_EMAIL_REQUESTED: (EventRoute(SEND_NOTIFICATION_EMAIL, QueueName.NOTIFICATIONS),),
}
