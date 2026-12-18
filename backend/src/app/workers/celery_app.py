"""The Celery application: broker settings, queues, and the beat (scheduler) timetable.

Run a worker:  celery -A app.workers.celery_app worker -Q default,webhooks --concurrency 4
Run the beat:  celery -A app.workers.celery_app beat     (exactly ONE beat process per system)
"""

from __future__ import annotations

from celery import Celery
from celery.signals import setup_logging, worker_process_init
from kombu import Queue

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.infrastructure.monitoring import init_error_monitoring
from app.workers.queues import QueueName

TASK_MODULES = [
    "app.workers.maintenance",
    "app.modules.organizations.tasks",
    "app.modules.contacts.tasks",
    "app.modules.identity.tasks",
    "app.modules.whatsapp_accounts.tasks",
    "app.modules.webhooks.tasks",
    "app.modules.messaging.tasks",
    "app.modules.automation.tasks",
    "app.modules.bulk.tasks",
    "app.modules.notifications.tasks",
]


def create_celery_app(settings: Settings) -> Celery:
    app = Celery(settings.app_name)
    broker_url = settings.redis_url.get_secret_value()
    app.conf.update(
        broker_url=broker_url,
        broker_connection_retry_on_startup=True,
        # Redis re-delivers a task that was not acknowledged within this time. It must be longer
        # than the longest task, or long tasks get delivered twice.
        broker_transport_options={"visibility_timeout": 3600},
        # Security + predictability: JSON only (pickle can execute code on load).
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        # We never read task return values; the database holds the results.
        task_ignore_result=True,
        result_backend=None,
        # Acknowledge AFTER the task finishes, so a crashed worker's task is re-delivered.
        # This is why every task must be idempotent.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,  # do not hoard tasks; fair distribution between workers
        task_time_limit=15 * 60,  # hard kill
        task_soft_time_limit=14 * 60,  # raises SoftTimeLimitExceeded first, to clean up
        task_default_queue=QueueName.DEFAULT.value,
        task_queues=[Queue(queue.value) for queue in QueueName],
        task_create_missing_queues=False,
        timezone="UTC",
        enable_utc=True,
        worker_hijack_root_logger=False,
        imports=TASK_MODULES,
        beat_schedule={
            "outbox-relay": {
                "task": "maintenance.relay_outbox",
                "schedule": settings.outbox_relay_interval_seconds,
                "options": {"queue": QueueName.DEFAULT.value, "expires": 30},
            },
            "purge-expired-idempotency-keys": {
                "task": "maintenance.purge_expired_idempotency_keys",
                "schedule": 3600.0,
                "options": {"queue": QueueName.DEFAULT.value},
            },
            "sync-all-whatsapp-templates": {
                "task": "whatsapp_accounts.sync_all_templates",
                "schedule": float(settings.meta_template_sync_interval_seconds),
                "options": {"queue": QueueName.DEFAULT.value},
            },
            "check-whatsapp-connection-health": {
                "task": "whatsapp_accounts.check_connection_health",
                "schedule": float(settings.meta_token_check_interval_seconds),
                "options": {"queue": QueueName.DEFAULT.value},
            },
            "sweep-outbound-messages": {
                "task": "messaging.sweep_outbound",
                "schedule": settings.messaging_sweep_interval_seconds,
                "options": {"queue": QueueName.OUTBOUND.value, "expires": 30},
            },
            "sweep-message-media": {
                "task": "messaging.sweep_media",
                "schedule": 300.0,
                "options": {"queue": QueueName.MEDIA.value, "expires": 120},
            },
            "sweep-contact-jobs": {
                "task": "contacts.sweep_jobs",
                "schedule": 300.0,
                "options": {"queue": QueueName.BULK.value, "expires": 120},
            },
            "bulk-tick": {
                "task": "bulk.tick",
                "schedule": settings.bulk_tick_interval_seconds,
                "options": {"queue": QueueName.BULK.value, "expires": 30},
            },
            "automation-check-no-reply": {
                "task": "automation.check_no_reply",
                "schedule": settings.automation_no_reply_interval_seconds,
                "options": {"queue": QueueName.AUTOMATION.value, "expires": 50},
            },
            "purge-expired-auth-sessions": {
                "task": "identity.purge_expired_sessions",
                "schedule": 6 * 3600.0,
                "options": {"queue": QueueName.DEFAULT.value},
            },
        },
    )
    return app


@setup_logging.connect
def _configure_celery_logging(**_kwargs: object) -> None:
    """Use our structured logging instead of Celery's default formatter."""
    settings = get_settings()
    configure_logging(level=settings.log_level, json_output=settings.log_json)


@worker_process_init.connect
def _reset_db_pool_after_fork(**_kwargs: object) -> None:
    """Each forked worker process must open its own DB connections (never share sockets)."""
    from app.db.session import get_database  # noqa: PLC0415  # imported lazily on purpose

    get_database().engine.dispose(close=False)
    init_error_monitoring(get_settings(), component="worker")


celery_app = create_celery_app(get_settings())
