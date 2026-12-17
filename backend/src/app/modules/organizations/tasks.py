"""Celery entry points for the organizations module. Thin wrappers around service functions.

The task opens its own transaction (``unit_of_work``); the real logic lives in the service so
it can be tested without Celery.
"""

from __future__ import annotations

from typing import Any

from celery import shared_task

from app.db.session import unit_of_work
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.tasks import AppTask
from app.modules.organizations.service import handle_organization_created

HANDLE_ORGANIZATION_CREATED = "organizations.handle_organization_created"


@shared_task(name=HANDLE_ORGANIZATION_CREATED, base=AppTask)
def handle_organization_created_task(*, envelope: dict[str, Any]) -> bool:
    with unit_of_work() as session:
        return handle_organization_created(session, EventEnvelope.from_message(envelope))
