"""Inbox report: volume, first response, resolution and reopens for a period (spec section 18).

Plain SQL over indexed columns (no summary tables): a period is at most a few months, and every
query is bounded by organization and time. Days are counted in the organization's time zone.

Definitions (also shown in the API description):
* opened: conversations created in the period.
* first response: from a conversation's creation to the first reply sent by a person from the
  inbox (automations and bulk sends do not count), for conversations created in the period.
* resolution: from creation, or the latest reopen before it, to each resolve in the period.
* reopens: conversations reopened (a customer wrote after it was resolved) in the period.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased

from app.core.time import utcnow
from app.db.tenancy import platform_scope
from app.modules.messaging.models import (
    Conversation,
    ConversationEvent,
    ConversationEventType,
    ConversationStatus,
    Message,
    MessageDirection,
    MessageSource,
)


@dataclass(frozen=True, slots=True)
class DurationStats:
    count: int
    median_seconds: float | None
    average_seconds: float | None


@dataclass(frozen=True, slots=True)
class InboxDay:
    day: date
    opened: int = 0
    resolved: int = 0
    inbound_messages: int = 0
    outbound_messages: int = 0


@dataclass(frozen=True, slots=True)
class InboxReport:
    opened: int
    reopened: int
    resolved: int
    inbound_messages: int
    outbound_messages: int
    outbound_by_source: dict[str, int]
    first_response: DurationStats
    resolution: DurationStats
    days: list[InboxDay] = field(default_factory=list)


def _local_day(column: InstrumentedAttribute[datetime], timezone: str) -> ColumnElement[date]:
    return func.date(func.timezone(timezone, column))


def _seconds_stats(session: Session, durations: Select[Any]) -> DurationStats:
    sub = durations.subquery()
    value = sub.c[0]
    row = session.execute(
        select(
            func.count(value),
            func.percentile_cont(0.5).within_group(value),
            func.avg(value),
        )
    ).one()
    return DurationStats(
        count=int(row[0] or 0),
        median_seconds=float(row[1]) if row[1] is not None else None,
        average_seconds=float(row[2]) if row[2] is not None else None,
    )


def inbox_report(
    session: Session,
    organization_id: UUID,
    *,
    since: datetime,
    until: datetime,
    timezone: str,
    team_id: UUID | None = None,
) -> InboxReport:
    """Needs the tenant bound (RLS)."""
    conv_filter = [Conversation.organization_id == organization_id]
    if team_id is not None:
        conv_filter.append(Conversation.team_id == team_id)

    # --- conversations opened, per day
    opened_day = _local_day(Conversation.created_at, timezone)
    opened_rows = session.execute(
        select(opened_day, func.count())
        .where(*conv_filter, Conversation.created_at >= since, Conversation.created_at < until)
        .group_by(opened_day)
    ).all()

    # --- resolves and reopens (history events), per day
    event_day = _local_day(ConversationEvent.created_at, timezone)

    def events_by_day(
        event_type: ConversationEventType, to_value: str | None
    ) -> list[tuple[date, int]]:
        query = (
            select(event_day, func.count())
            .join(
                Conversation,
                and_(
                    Conversation.id == ConversationEvent.conversation_id,
                    Conversation.organization_id == ConversationEvent.organization_id,
                ),
            )
            .where(
                *conv_filter,
                ConversationEvent.organization_id == organization_id,
                ConversationEvent.event_type == event_type,
                ConversationEvent.created_at >= since,
                ConversationEvent.created_at < until,
            )
            .group_by(event_day)
        )
        if to_value is not None:
            query = query.where(ConversationEvent.to_value == to_value)
        return [(row[0], row[1]) for row in session.execute(query)]

    resolved_rows = events_by_day(
        ConversationEventType.STATUS_CHANGED, ConversationStatus.RESOLVED.value
    )
    reopened_rows = events_by_day(ConversationEventType.REOPENED, None)

    # --- messages, per day and direction, and outbound by source
    message_join = and_(
        Conversation.id == Message.conversation_id,
        Conversation.organization_id == Message.organization_id,
    )
    message_day = _local_day(Message.occurred_at, timezone)
    message_rows = session.execute(
        select(
            message_day,
            Message.direction,
            Message.source,
            func.count(),
        )
        .join(Conversation, message_join)
        .where(
            *conv_filter,
            Message.organization_id == organization_id,
            Message.occurred_at >= since,
            Message.occurred_at < until,
        )
        .group_by(message_day, Message.direction, Message.source)
    ).all()

    # --- first response: creation -> first reply from a person in the inbox
    first_reply = (
        select(func.min(Message.occurred_at))
        .where(
            Message.organization_id == Conversation.organization_id,
            Message.conversation_id == Conversation.id,
            Message.direction == MessageDirection.OUTBOUND,
            Message.source == MessageSource.INBOX_AGENT,
            Message.occurred_at >= Conversation.created_at,
        )
        .correlate(Conversation)
        .scalar_subquery()
    )
    first_response = _seconds_stats(
        session,
        select(func.extract("epoch", first_reply - Conversation.created_at).label("seconds")).where(
            *conv_filter,
            Conversation.created_at >= since,
            Conversation.created_at < until,
            first_reply.is_not(None),
        ),
    )

    # --- resolution: (creation or latest reopen before it) -> each resolve in the period
    reopen = aliased(ConversationEvent)
    latest_reopen = (
        select(func.max(reopen.created_at))
        .where(
            reopen.organization_id == ConversationEvent.organization_id,
            reopen.conversation_id == ConversationEvent.conversation_id,
            reopen.event_type == ConversationEventType.REOPENED,
            reopen.created_at < ConversationEvent.created_at,
        )
        .correlate(ConversationEvent)
        .scalar_subquery()
    )
    started = func.greatest(
        Conversation.created_at, func.coalesce(latest_reopen, Conversation.created_at)
    )
    resolution = _seconds_stats(
        session,
        select(func.extract("epoch", ConversationEvent.created_at - started).label("seconds"))
        .join(
            Conversation,
            and_(
                Conversation.id == ConversationEvent.conversation_id,
                Conversation.organization_id == ConversationEvent.organization_id,
            ),
        )
        .where(
            *conv_filter,
            ConversationEvent.organization_id == organization_id,
            ConversationEvent.event_type == ConversationEventType.STATUS_CHANGED,
            ConversationEvent.to_value == ConversationStatus.RESOLVED.value,
            ConversationEvent.created_at >= since,
            ConversationEvent.created_at < until,
        ),
    )

    # --- assemble
    days: dict[date, dict[str, int]] = {}

    def bump(day: date, key: str, amount: int) -> None:
        days.setdefault(day, {}).setdefault(key, 0)
        days[day][key] += amount

    for day, count in opened_rows:
        bump(day, "opened", count)
    for day, count in resolved_rows:
        bump(day, "resolved", count)
    by_source: dict[str, int] = {}
    inbound = outbound = 0
    for day, direction, source, count in message_rows:
        if direction is MessageDirection.INBOUND:
            inbound += count
            bump(day, "inbound_messages", count)
        else:
            outbound += count
            bump(day, "outbound_messages", count)
            by_source[source.value] = by_source.get(source.value, 0) + count

    return InboxReport(
        opened=sum(count for _, count in opened_rows),
        reopened=sum(count for _, count in reopened_rows),
        resolved=sum(count for _, count in resolved_rows),
        inbound_messages=inbound,
        outbound_messages=outbound,
        outbound_by_source=dict(sorted(by_source.items())),
        first_response=first_response,
        resolution=resolution,
        days=[InboxDay(day=day, **values) for day, values in sorted(days.items())],
    )


def recent_outbound_outcomes(session: Session, *, minutes: int = 15) -> dict[str, int]:
    """Outbound messages created in the last ``minutes``, by processing state, across every
    organization (platform metrics; counts only)."""
    since = utcnow() - timedelta(minutes=minutes)
    with platform_scope(session):
        return {
            (state.value if state is not None else "none"): count
            for state, count in session.execute(
                select(Message.processing_state, func.count())
                .where(
                    Message.direction == MessageDirection.OUTBOUND,
                    Message.created_at >= since,
                )
                .group_by(Message.processing_state)
            )
        }
