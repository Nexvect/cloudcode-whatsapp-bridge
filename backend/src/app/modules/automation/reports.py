"""Automation report: how often each rule matched, and what failed, in a period (spec 18)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.modules.automation.models import (
    ActionOutcome,
    AutomationActionLog,
    AutomationExecution,
    AutomationRule,
)


@dataclass(frozen=True, slots=True)
class RuleActivity:
    rule_id: UUID
    rule_name: str
    executions: int
    by_status: dict[str, int] = field(default_factory=dict)
    failed_actions: int = 0


@dataclass(frozen=True, slots=True)
class ActionFailure:
    action_type: str
    error_code: str | None
    count: int


@dataclass(frozen=True, slots=True)
class AutomationReport:
    executions: int
    by_status: dict[str, int]
    rules: list[RuleActivity]
    failures: list[ActionFailure]


def automation_report(
    session: Session, organization_id: UUID, *, since: datetime, until: datetime
) -> AutomationReport:
    """Needs the tenant bound (RLS). Executions are counted by when they started."""
    in_period = (
        AutomationExecution.organization_id == organization_id,
        AutomationExecution.started_at >= since,
        AutomationExecution.started_at < until,
    )
    status_rows = session.execute(
        select(AutomationExecution.rule_id, AutomationExecution.status, func.count())
        .where(*in_period)
        .group_by(AutomationExecution.rule_id, AutomationExecution.status)
    ).all()
    failed_rows = session.execute(
        select(
            AutomationExecution.rule_id,
            AutomationActionLog.action_type,
            AutomationActionLog.error_code,
            func.count(),
        )
        .join(
            AutomationExecution,
            and_(
                AutomationExecution.id == AutomationActionLog.execution_id,
                AutomationExecution.organization_id == AutomationActionLog.organization_id,
            ),
        )
        .where(
            *in_period,
            AutomationActionLog.organization_id == organization_id,
            AutomationActionLog.outcome == ActionOutcome.FAILED,
        )
        .group_by(
            AutomationExecution.rule_id,
            AutomationActionLog.action_type,
            AutomationActionLog.error_code,
        )
    ).all()
    rule_ids = {row[0] for row in status_rows}
    names: dict[UUID, str] = {}
    if rule_ids:
        names = dict(
            session.execute(
                select(AutomationRule.id, AutomationRule.name).where(
                    AutomationRule.organization_id == organization_id,
                    AutomationRule.id.in_(rule_ids),
                )
            ).all()
        )
    per_rule: dict[UUID, dict[str, int]] = {}
    totals: dict[str, int] = {}
    for rule_id, status, count in status_rows:
        per_rule.setdefault(rule_id, {})[status.value] = count
        totals[status.value] = totals.get(status.value, 0) + count
    failed_per_rule: dict[UUID, int] = {}
    failures: dict[tuple[str, str | None], int] = {}
    for rule_id, action_type, error_code, count in failed_rows:
        failed_per_rule[rule_id] = failed_per_rule.get(rule_id, 0) + count
        failures[(action_type, error_code)] = failures.get((action_type, error_code), 0) + count
    rules = [
        RuleActivity(
            rule_id=rule_id,
            rule_name=names.get(rule_id, "(deleted rule)"),
            executions=sum(statuses.values()),
            by_status=dict(sorted(statuses.items())),
            failed_actions=failed_per_rule.get(rule_id, 0),
        )
        for rule_id, statuses in per_rule.items()
    ]
    rules.sort(key=lambda rule: (-rule.executions, rule.rule_name))
    return AutomationReport(
        executions=sum(totals.values()),
        by_status=dict(sorted(totals.items())),
        rules=rules,
        failures=sorted(
            (ActionFailure(action_type=a, error_code=e, count=c) for (a, e), c in failures.items()),
            key=lambda item: -item.count,
        ),
    )
