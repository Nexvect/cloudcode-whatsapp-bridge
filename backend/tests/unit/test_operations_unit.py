"""Phase 9 building blocks: report periods and the audit CSV export."""

from __future__ import annotations

import csv
import io
from datetime import date
from uuid import uuid4

import pytest

from app.core.errors import ValidationFailedError
from app.core.time import utcnow
from app.infrastructure.audit import AuditActorType, AuditEvent, audit_events_csv
from app.modules.reports.period import resolve_period


class TestPeriod:
    def test_days_are_whole_days_in_the_organization_time_zone(self) -> None:
        period = resolve_period(
            date(2026, 12, 1), date(2026, 12, 7), timezone="Asia/Karachi", max_days=92
        )
        assert period.since.isoformat() == "2026-12-01T00:00:00+05:00"
        assert period.until.isoformat() == "2026-12-08T00:00:00+05:00"

    def test_defaults_to_the_last_seven_days(self) -> None:
        period = resolve_period(None, None, timezone="UTC", max_days=92)
        assert (period.last_day - period.first_day).days == 6

    def test_unknown_time_zone_falls_back_to_utc(self) -> None:
        period = resolve_period(None, None, timezone="Not/AZone", max_days=92)
        assert period.timezone == "UTC"

    @pytest.mark.parametrize(
        ("first", "last"),
        [(date(2026, 2, 1), date(2026, 1, 1)), (date(2026, 1, 1), date(2026, 12, 1))],
    )
    def test_backwards_or_too_long_is_refused(self, first: date, last: date) -> None:
        with pytest.raises(ValidationFailedError):
            resolve_period(first, last, timezone="UTC", max_days=92)


def test_audit_csv_neutralises_spreadsheet_formulas() -> None:
    event = AuditEvent(
        id=uuid4(),
        occurred_at=utcnow(),
        organization_id=uuid4(),
        actor_type=AuditActorType.USER,
        actor_user_id=None,
        action="contact.updated",
        entity_type="contact",
        entity_id='=HYPERLINK("http://evil.test")',
        summary={"name": "+1 555"},
        ip_address=None,
        request_id=None,
    )
    rows = list(csv.reader(io.StringIO(audit_events_csv([event]))))
    assert rows[0][0] == "id"
    record = dict(zip(rows[0], rows[1], strict=True))
    assert record["entity_id"].startswith("'=")
    assert record["action"] == "contact.updated"
