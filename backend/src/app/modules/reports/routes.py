"""``/organizations/{id}/reports/...``: inbox, bulk and automation reports.

Periods are whole days in the organization's time zone (``first_day``..``last_day``,
inclusive; default the last 7 days).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.errors import NotFoundError
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.modules.automation import automation_report
from app.modules.bulk import bulk_report
from app.modules.identity import OrgAccess, Permission, require_org_access
from app.modules.messaging import inbox_report
from app.modules.organizations import OrganizationService
from app.modules.reports.period import Period, resolve_period
from app.modules.reports.schemas import (
    AutomationReportRead,
    BulkReportRead,
    InboxReportRead,
    PeriodRead,
)
from app.modules.teams import is_active_team

router = APIRouter(prefix="/organizations/{organization_id}/reports", tags=["reports"])

ReportsRead = Annotated[OrgAccess, Depends(require_org_access(Permission.REPORTS_READ))]
BulkReportsRead = Annotated[OrgAccess, Depends(require_org_access(Permission.BULK_REPORTS_READ))]
FirstDay = Annotated[date | None, Query(description="First day (organization time zone)")]
LastDay = Annotated[date | None, Query(description="Last day, inclusive (default today)")]


class TeamNotFoundError(NotFoundError):
    code = "TEAM_NOT_FOUND"
    default_message = "No such team."


def _period(
    access: OrgAccess,
    session: DbSession,
    settings: AppSettings,
    first_day: date | None,
    last_day: date | None,
) -> Period:
    organization = OrganizationService(session, settings).find_organization(access.organization_id)
    timezone = organization.timezone if organization else "UTC"
    return resolve_period(
        first_day, last_day, timezone=timezone, max_days=settings.reports_max_range_days
    )


def _period_read(period: Period) -> PeriodRead:
    return PeriodRead(
        first_day=period.first_day, last_day=period.last_day, timezone=period.timezone
    )


@router.get(
    "/inbox",
    summary="Inbox volume, first response, resolution and reopens",
    description="First response = creation to the first reply a person sent from the inbox. "
    "Resolution = creation (or the latest reopen) to each resolve in the period.",
)
def get_inbox_report(
    access: ReportsRead,
    session: DbSession,
    settings: AppSettings,
    first_day: FirstDay = None,
    last_day: LastDay = None,
    team_id: UUID | None = None,
) -> InboxReportRead:
    period = _period(access, session, settings, first_day, last_day)
    if team_id is not None and not is_active_team(session, access.organization_id, team_id):
        raise TeamNotFoundError
    report = inbox_report(
        session,
        access.organization_id,
        since=period.since,
        until=period.until,
        timezone=period.timezone,
        team_id=team_id,
    )
    return InboxReportRead.model_validate(
        {**asdict(report), "period": _period_read(period), "team_id": team_id}
    )


@router.get("/bulk", summary="Outcomes of the bulk runs created in the period")
def get_bulk_report(
    access: BulkReportsRead,
    session: DbSession,
    settings: AppSettings,
    first_day: FirstDay = None,
    last_day: LastDay = None,
) -> BulkReportRead:
    period = _period(access, session, settings, first_day, last_day)
    report = bulk_report(session, access.organization_id, since=period.since, until=period.until)
    return BulkReportRead.model_validate({**asdict(report), "period": _period_read(period)})


@router.get("/automation", summary="Rule matches and action failures in the period")
def get_automation_report(
    access: ReportsRead,
    session: DbSession,
    settings: AppSettings,
    first_day: FirstDay = None,
    last_day: LastDay = None,
) -> AutomationReportRead:
    period = _period(access, session, settings, first_day, last_day)
    report = automation_report(
        session, access.organization_id, since=period.since, until=period.until
    )
    return AutomationReportRead.model_validate({**asdict(report), "period": _period_read(period)})
