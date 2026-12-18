"""API shapes for reports."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _FromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PeriodRead(_FromAttributes):
    first_day: date
    last_day: date
    timezone: str


class DurationStatsRead(_FromAttributes):
    count: int
    median_seconds: float | None
    average_seconds: float | None


class InboxDayRead(_FromAttributes):
    day: date
    opened: int
    resolved: int
    inbound_messages: int
    outbound_messages: int


class InboxReportRead(_FromAttributes):
    period: PeriodRead
    team_id: UUID | None
    opened: int
    reopened: int
    resolved: int
    inbound_messages: int
    outbound_messages: int
    outbound_by_source: dict[str, int]
    first_response: DurationStatsRead
    resolution: DurationStatsRead
    days: list[InboxDayRead]


class RunOutcomeRead(_FromAttributes):
    run_id: UUID
    job_id: UUID
    job_name: str
    number: int
    status: str
    created_at: datetime
    finished_at: datetime | None
    total_recipients: int
    eligible_recipients: int
    by_state: dict[str, int]
    by_delivery: dict[str, int]


class BulkReportRead(_FromAttributes):
    period: PeriodRead
    runs: list[RunOutcomeRead]
    totals_by_state: dict[str, int]
    totals_by_delivery: dict[str, int]
    truncated: bool


class RuleActivityRead(_FromAttributes):
    rule_id: UUID
    rule_name: str
    executions: int
    by_status: dict[str, int]
    failed_actions: int


class ActionFailureRead(_FromAttributes):
    action_type: str
    error_code: str | None
    count: int


class AutomationReportRead(_FromAttributes):
    period: PeriodRead
    executions: int
    by_status: dict[str, int]
    rules: list[RuleActivityRead]
    failures: list[ActionFailureRead]
