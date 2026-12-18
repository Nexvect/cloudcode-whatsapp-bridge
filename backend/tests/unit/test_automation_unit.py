"""Phase 7 building blocks that need no database: rule shapes and condition matching."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.automation.definition import BusinessHoursCondition, RuleDefinition
from app.modules.automation.matching import MatchInput, evaluate, within_hours


def rule(
    conditions: list[dict[str, Any]], actions: list[dict[str, Any]] | None = None
) -> RuleDefinition:
    return RuleDefinition.model_validate(
        {"conditions": conditions, "actions": actions or [{"type": "reply_text", "text": "Hi"}]}
    )


def facts(text: str | None = "hello", **extra: object) -> MatchInput:
    values: dict[str, object] = {
        "occurred_at": datetime(2026, 12, 14, 10, 0, tzinfo=UTC),  # a Monday
        "text": text,
        "message_type": "text",
    }
    values.update(extra)
    return MatchInput(**values)  # type: ignore[arg-type]


class TestDefinition:
    def test_minimal_rule(self) -> None:
        definition = rule([])
        assert definition.schema_version == 1
        assert evaluate(definition, facts()).matched

    def test_needs_an_action(self) -> None:
        with pytest.raises(ValidationError):
            RuleDefinition.model_validate({"conditions": [], "actions": []})

    def test_at_most_five_actions(self) -> None:
        note = {"type": "add_note", "text": "x"}
        with pytest.raises(ValidationError):
            rule([], [note] * 6)

    def test_one_reply_per_rule(self) -> None:
        with pytest.raises(ValidationError):
            rule([], [{"type": "reply_text", "text": "a"}, {"type": "reply_text", "text": "b"}])

    def test_unknown_fields_are_refused(self) -> None:
        with pytest.raises(ValidationError):
            rule([{"type": "keywords", "keywords": ["a"], "surprise": True}])

    def test_bad_pattern_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            rule([{"type": "regex", "pattern": "(unclosed"}])

    def test_bad_timezone_is_refused(self) -> None:
        window = {"days": ["mon"], "start": "09:00", "end": "17:00"}
        with pytest.raises(ValidationError):
            rule([{"type": "business_hours", "timezone": "Mars/Base", "windows": [window]}])

    def test_notify_needs_someone(self) -> None:
        with pytest.raises(ValidationError):
            rule([], [{"type": "notify", "message": "look", "user_ids": [], "team_ids": []}])


class TestKeywords:
    @pytest.mark.parametrize(
        ("mode", "text", "expected"),
        [
            ("contains", "What is the PRICE?", True),
            ("contains", "priceless", False),  # whole words only
            ("contains", "ｐｒｉｃｅ please", True),  # full-width letters fold  # noqa: RUF001
            ("exact", "  price  ", True),
            ("exact", "price please", False),
            ("starts_with", "price please", True),
            ("starts_with", "the price", False),
        ],
    )
    def test_modes(self, mode: str, text: str, expected: bool) -> None:
        definition = rule([{"type": "keywords", "keywords": ["price"], "mode": mode}])
        assert evaluate(definition, facts(text)).matched is expected

    def test_case_sensitive(self) -> None:
        definition = rule([{"type": "keywords", "keywords": ["SALE"], "case_sensitive": True}])
        assert evaluate(definition, facts("big SALE")).matched
        assert not evaluate(definition, facts("big sale")).matched

    def test_special_characters_are_literal(self) -> None:
        definition = rule([{"type": "keywords", "keywords": ["a.b"]}])
        assert evaluate(definition, facts("see a.b now")).matched
        assert not evaluate(definition, facts("see axb now")).matched

    def test_no_text_never_matches(self) -> None:
        definition = rule([{"type": "keywords", "keywords": ["price"]}])
        assert not evaluate(definition, facts(None)).matched


class TestRegex:
    def test_match(self) -> None:
        definition = rule([{"type": "regex", "pattern": r"order\s*#?\d{4,}"}])
        assert evaluate(definition, facts("where is ORDER #12345")).matched

    def test_slow_pattern_times_out_as_no_match(self) -> None:
        definition = rule([{"type": "regex", "pattern": "(a|aa)+$"}])
        result = evaluate(definition, facts("a" * 4000 + "b"))
        assert not result.matched
        assert result.timed_out


class TestBusinessHours:
    def hours(self, **extra: object) -> dict[str, object]:
        return {
            "type": "business_hours",
            "timezone": "Asia/Karachi",
            "windows": [
                {"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:00", "end": "17:00"}
            ],
            **extra,
        }

    def test_inside_and_outside(self) -> None:
        inside = rule([self.hours()])
        outside = rule([self.hours(inside=False)])
        monday_ten_karachi = datetime(2026, 12, 14, 5, 0, tzinfo=UTC)  # 10:00 in Karachi
        monday_late = datetime(2026, 12, 14, 13, 0, tzinfo=UTC)  # 18:00 in Karachi
        assert evaluate(inside, facts(occurred_at=monday_ten_karachi)).matched
        assert not evaluate(inside, facts(occurred_at=monday_late)).matched
        assert evaluate(outside, facts(occurred_at=monday_late)).matched

    def test_end_is_exclusive(self) -> None:
        definition = rule([self.hours()])
        five_pm = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
        assert not evaluate(definition, facts(occurred_at=five_pm)).matched

    def test_overnight_window(self) -> None:
        condition = RuleDefinition.model_validate(
            {
                "conditions": [
                    {
                        "type": "business_hours",
                        "timezone": "UTC",
                        "windows": [{"days": ["fri"], "start": "22:00", "end": "02:00"}],
                    }
                ],
                "actions": [{"type": "reply_text", "text": "x"}],
            }
        ).conditions[0]
        assert isinstance(condition, BusinessHoursCondition)
        assert within_hours(condition, datetime(2026, 12, 18, 23, 0, tzinfo=UTC))  # Fri 23:00
        assert within_hours(condition, datetime(2026, 12, 19, 1, 0, tzinfo=UTC))  # Sat 01:00
        assert not within_hours(condition, datetime(2026, 12, 19, 3, 0, tzinfo=UTC))
        assert not within_hours(condition, datetime(2026, 12, 18, 1, 0, tzinfo=UTC))  # Fri 01:00


class TestOtherConditions:
    def test_tags(self) -> None:
        vip, late = uuid4(), uuid4()
        tags = frozenset({vip})
        any_rule = rule([{"type": "contact_tags", "tag_ids": [vip, late], "match": "any"}])
        all_rule = rule([{"type": "contact_tags", "tag_ids": [vip, late], "match": "all"}])
        none_rule = rule([{"type": "contact_tags", "tag_ids": [late], "match": "none"}])
        assert evaluate(any_rule, facts(contact_tag_ids=tags)).matched
        assert not evaluate(all_rule, facts(contact_tag_ids=tags)).matched
        assert evaluate(none_rule, facts(contact_tag_ids=tags)).matched

    def test_first_message_and_type(self) -> None:
        first = rule([{"type": "first_message", "value": True}])
        images = rule([{"type": "message_type", "message_types": ["image"]}])
        assert evaluate(first, facts(is_first_message=True)).matched
        assert not evaluate(first, facts(is_first_message=False)).matched
        assert not evaluate(images, facts()).matched
        assert evaluate(images, facts(message_type="image")).matched

    def test_all_conditions_must_hold(self) -> None:
        definition = rule(
            [
                {"type": "keywords", "keywords": ["price"]},
                {"type": "first_message", "value": True},
            ]
        )
        result = evaluate(definition, facts("price?", is_first_message=False))
        assert not result.matched
        assert [check.matched for check in result.checks] == [True, False]
