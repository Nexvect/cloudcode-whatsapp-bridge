"""Bulk report: each run that started in a period, with its recipient and delivery outcomes."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.tenancy import platform_scope
from app.modules.bulk.models import BulkJob, BulkRun, BulkRunRecipient
from app.modules.messaging import bulk_delivery_view

MAX_RUNS = 200


@dataclass(frozen=True, slots=True)
class RunOutcome:
    run_id: UUID
    job_id: UUID
    job_name: str
    number: int
    status: str
    created_at: datetime
    finished_at: datetime | None
    total_recipients: int
    eligible_recipients: int
    by_state: dict[str, int] = field(default_factory=dict)
    by_delivery: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class BulkReport:
    runs: list[RunOutcome]
    totals_by_state: dict[str, int]
    totals_by_delivery: dict[str, int]
    truncated: bool


def bulk_report(
    session: Session, organization_id: UUID, *, since: datetime, until: datetime
) -> BulkReport:
    """Needs the tenant bound (RLS). Runs are picked by when they were created."""
    runs = session.execute(
        select(BulkRun, BulkJob.name)
        .join(BulkJob, BulkJob.id == BulkRun.job_id)
        .where(
            BulkRun.organization_id == organization_id,
            BulkJob.organization_id == organization_id,
            BulkRun.created_at >= since,
            BulkRun.created_at < until,
        )
        .order_by(BulkRun.created_at.desc())
        .limit(MAX_RUNS + 1)
    ).all()
    truncated = len(runs) > MAX_RUNS
    runs = runs[:MAX_RUNS]
    run_ids = [run.id for run, _ in runs]
    by_state: dict[UUID, dict[str, int]] = {}
    by_delivery: dict[UUID, dict[str, int]] = {}
    if run_ids:
        for run_id, state, count in session.execute(
            select(BulkRunRecipient.run_id, BulkRunRecipient.state, func.count())
            .where(
                BulkRunRecipient.organization_id == organization_id,
                BulkRunRecipient.run_id.in_(run_ids),
            )
            .group_by(BulkRunRecipient.run_id, BulkRunRecipient.state)
        ):
            by_state.setdefault(run_id, {})[state.value] = count
        view = bulk_delivery_view(organization_id)
        for run_id, delivery, count in session.execute(
            select(BulkRunRecipient.run_id, view.c.delivery, func.count())
            .join(view, view.c.message_id == BulkRunRecipient.message_id)
            .where(
                BulkRunRecipient.organization_id == organization_id,
                BulkRunRecipient.run_id.in_(run_ids),
            )
            .group_by(BulkRunRecipient.run_id, view.c.delivery)
        ):
            by_delivery.setdefault(run_id, {})[str(delivery)] = count

    def total(parts: dict[UUID, dict[str, int]]) -> dict[str, int]:
        summed: dict[str, int] = {}
        for counts in parts.values():
            for key, count in counts.items():
                summed[key] = summed.get(key, 0) + count
        return dict(sorted(summed.items()))

    return BulkReport(
        runs=[
            RunOutcome(
                run_id=run.id,
                job_id=run.job_id,
                job_name=name,
                number=run.number,
                status=run.status.value,
                created_at=run.created_at,
                finished_at=run.finished_at,
                total_recipients=run.total_recipients,
                eligible_recipients=run.eligible_recipients,
                by_state=dict(sorted(by_state.get(run.id, {}).items())),
                by_delivery=dict(sorted(by_delivery.get(run.id, {}).items())),
            )
            for run, name in runs
        ],
        totals_by_state=total(by_state),
        totals_by_delivery=total(by_delivery),
        truncated=truncated,
    )


def active_run_counts(session: Session) -> dict[str, int]:
    """Runs that are not finished, by status, across every organization (platform metrics)."""
    unfinished = ("preparing", "queued", "running", "pause_requested", "paused", "cancel_requested")
    with platform_scope(session):
        return {
            status.value: count
            for status, count in session.execute(
                select(BulkRun.status, func.count())
                .where(BulkRun.status.in_(unfinished))
                .group_by(BulkRun.status)
            )
        }
