"""Checking a rule's conditions against one event. Pure functions: no database, no clock.

The engine gathers the facts (the text, the tags, the time) into a ``MatchInput`` and asks
``evaluate``. The dry-run panel uses the same function, so what the panel shows is what the
engine would do.

Patterns run with a time limit (``regex``'s ``timeout``), on at most ``MAX_TEXT_LENGTH``
characters. A pattern that runs out of time counts as "no match" and is reported, so a badly
written rule can slow nothing down and can never act by accident.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import regex

from app.modules.automation.definition import (
    WEEKDAY_ORDER,
    BusinessHoursCondition,
    Condition,
    ContactTagsCondition,
    FirstMessageCondition,
    KeywordCondition,
    KeywordMode,
    MessageTypeCondition,
    RegexCondition,
    RuleDefinition,
    TagMatch,
)

MAX_TEXT_LENGTH = 4096
REGEX_TIMEOUT_SECONDS = 0.05


@dataclass(frozen=True, slots=True)
class MatchInput:
    """The facts about one event. ``text`` is None when there is no message to read (a "no
    reply" check); message conditions then never match."""

    occurred_at: datetime  # timezone-aware
    text: str | None = None
    message_type: str | None = None
    is_first_message: bool = False
    contact_tag_ids: frozenset[UUID] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class ConditionCheck:
    type: str
    matched: bool
    note: str | None = None  # why it did not match, when that is not obvious


@dataclass(frozen=True, slots=True)
class Evaluation:
    matched: bool
    checks: tuple[ConditionCheck, ...]

    @property
    def timed_out(self) -> bool:
        return any(check.note == "pattern_timed_out" for check in self.checks)


def _normalize(text: str, *, case_sensitive: bool) -> str:
    # NFKC folds look-alike forms (full-width letters) so full-width "price" matches "price".
    folded = unicodedata.normalize("NFKC", text)[:MAX_TEXT_LENGTH]
    folded = " ".join(folded.split())
    return folded if case_sensitive else folded.casefold()


def _keyword_matches(condition: KeywordCondition, text: str) -> bool:
    body = _normalize(text, case_sensitive=condition.case_sensitive)
    for raw in condition.keywords:
        keyword = _normalize(raw, case_sensitive=condition.case_sensitive)
        if not keyword:
            continue
        if condition.mode is KeywordMode.EXACT:
            if body == keyword:
                return True
            continue
        # A whole word or phrase: "price" matches "the price?" but not "priceless". The
        # keyword is escaped, so this pattern is a plain literal search (no backtracking).
        literal = re.escape(keyword)
        if condition.mode is KeywordMode.STARTS_WITH:
            pattern = rf"^{literal}(?!\w)"
        else:
            pattern = rf"(?<!\w){literal}(?!\w)"
        if re.search(pattern, body):
            return True
    return False


def _regex_check(condition: RegexCondition, text: str) -> ConditionCheck:
    flags = 0 if condition.case_sensitive else regex.IGNORECASE
    try:
        found = regex.search(
            condition.pattern,
            unicodedata.normalize("NFKC", text)[:MAX_TEXT_LENGTH],
            flags,
            timeout=REGEX_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        return ConditionCheck("regex", matched=False, note="pattern_timed_out")
    return ConditionCheck("regex", matched=found is not None)


def within_hours(condition: BusinessHoursCondition, at: datetime) -> bool:
    local = at.astimezone(ZoneInfo(condition.timezone))
    today = WEEKDAY_ORDER[local.weekday()]
    yesterday = WEEKDAY_ORDER[(local - timedelta(days=1)).weekday()]
    now = local.time().replace(tzinfo=None)
    for window in condition.windows:
        start, end = window.start_time(), window.end_time()
        if start < end:
            if today in window.days and start <= now < end:
                return True
        # Past midnight: the evening part belongs to the listed day, the early-morning part
        # to the day after it.
        elif (today in window.days and now >= start) or (yesterday in window.days and now < end):
            return True
    return False


def _tags_match(condition: ContactTagsCondition, tags: frozenset[UUID]) -> bool:
    wanted = set(condition.tag_ids)
    if condition.match is TagMatch.ALL:
        return wanted <= tags
    if condition.match is TagMatch.NONE:
        return not (wanted & tags)
    return bool(wanted & tags)


def check(condition: Condition, facts: MatchInput) -> ConditionCheck:  # noqa: PLR0911
    if isinstance(condition, KeywordCondition):
        if facts.text is None:
            return ConditionCheck(condition.type, matched=False, note="no_text")
        return ConditionCheck(condition.type, matched=_keyword_matches(condition, facts.text))
    if isinstance(condition, RegexCondition):
        if facts.text is None:
            return ConditionCheck(condition.type, matched=False, note="no_text")
        return _regex_check(condition, facts.text)
    if isinstance(condition, MessageTypeCondition):
        return ConditionCheck(
            condition.type,
            matched=facts.message_type is not None
            and facts.message_type in condition.message_types,
        )
    if isinstance(condition, BusinessHoursCondition):
        inside = within_hours(condition, facts.occurred_at)
        return ConditionCheck(condition.type, matched=inside is condition.inside)
    if isinstance(condition, ContactTagsCondition):
        return ConditionCheck(condition.type, matched=_tags_match(condition, facts.contact_tag_ids))
    if isinstance(condition, FirstMessageCondition):
        return ConditionCheck(condition.type, matched=facts.is_first_message is condition.value)
    raise AssertionError(f"unhandled condition {condition!r}")  # pragma: no cover


def evaluate(definition: RuleDefinition, facts: MatchInput) -> Evaluation:
    """Every condition must hold. A rule with no conditions always matches."""
    checks = tuple(check(condition, facts) for condition in definition.conditions)
    return Evaluation(matched=all(item.matched for item in checks), checks=checks)
