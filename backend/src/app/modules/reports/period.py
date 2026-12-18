"""A report period: whole days in the organization's time zone, turned into UTC instants."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.errors import ValidationFailedError
from app.core.time import utcnow

DEFAULT_DAYS = 7


@dataclass(frozen=True, slots=True)
class Period:
    first_day: date
    last_day: date
    timezone: str
    since: datetime  # inclusive, UTC
    until: datetime  # exclusive, UTC


def resolve_period(
    first_day: date | None, last_day: date | None, *, timezone: str, max_days: int
) -> Period:
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone, timezone = ZoneInfo("UTC"), "UTC"
    today = utcnow().astimezone(zone).date()
    last = last_day or today
    first = first_day or (last - timedelta(days=DEFAULT_DAYS - 1))
    if first > last:
        raise ValidationFailedError("The period's first day must not be after its last day.")
    if (last - first).days + 1 > max_days:
        raise ValidationFailedError(f"A report covers at most {max_days} days.")
    return Period(
        first_day=first,
        last_day=last,
        timezone=timezone,
        since=datetime.combine(first, time.min, tzinfo=zone),
        until=datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone),
    )
