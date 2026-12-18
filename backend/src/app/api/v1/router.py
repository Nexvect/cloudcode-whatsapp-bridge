"""Version 1 API: mounts every module's router under ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from app.modules.audit.routes import platform_router as platform_audit_router
from app.modules.audit.routes import router as audit_router
from app.modules.automation.routes import router as automation_router
from app.modules.bulk.routes import router as bulk_router
from app.modules.contacts.routes import router as contacts_router
from app.modules.identity.routes import auth_router, me_router, members_router
from app.modules.messaging.routes import platform_router as outbound_pauses_router
from app.modules.messaging.routes import router as messaging_router
from app.modules.notifications.routes import router as notifications_router
from app.modules.operations.routes import org_support_router, support_router
from app.modules.operations.routes import router as operations_router
from app.modules.organizations.routes import router as organizations_router
from app.modules.reports.routes import router as reports_router
from app.modules.teams.routes import router as teams_router
from app.modules.webhooks.routes import router as webhooks_router
from app.modules.whatsapp_accounts.routes import router as whatsapp_router

api_v1_router = APIRouter(prefix="/api/v1")
for router in (
    auth_router,
    me_router,
    organizations_router,
    members_router,
    teams_router,
    audit_router,
    whatsapp_router,
    contacts_router,
    messaging_router,
    automation_router,
    bulk_router,
    outbound_pauses_router,
    webhooks_router,
    notifications_router,
    reports_router,
    operations_router,
    platform_audit_router,
    support_router,
    org_support_router,
):
    api_v1_router.include_router(router)
