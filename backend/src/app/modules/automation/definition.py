"""What a rule says, as data: its conditions and its actions (spec section 12).

A rule is plain JSON checked by these Pydantic models. There are no expressions, scripts or
templates that run code: every condition is one of a few fixed shapes, and every action calls
a service that already exists (messaging, inbox, contacts). Saving a rule that does not fit
these shapes fails with a 422 that names the field.

``schema_version`` is stored with every rule, so a later change to these shapes can migrate
old rules instead of guessing what they meant.
"""

from __future__ import annotations

import re
from datetime import time
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import regex
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

DEFINITION_SCHEMA_VERSION = 1

MAX_CONDITIONS = 10
MAX_ACTIONS = 5  # also the most actions one execution can run (spec 12: max actions per run)
MAX_KEYWORDS = 50
MAX_PATTERN_LENGTH = 200
MAX_TAGS = 20
MAX_SCHEDULE_WINDOWS = 14
MAX_TEMPLATE_PARAMETERS = 20

Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
TemplateParameter = Annotated[str, StringConstraints(min_length=1, max_length=1024)]


class _Shape(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- conditions ----------------------------------------------------------------------------------


class KeywordMode(StrEnum):
    CONTAINS = "contains"  # the keyword appears as a whole word or phrase
    EXACT = "exact"  # the whole message is the keyword (ignoring case and outer spaces)
    STARTS_WITH = "starts_with"


class KeywordCondition(_Shape):
    """The customer's text (or a file's caption) contains one of these words."""

    type: Literal["keywords"] = "keywords"
    keywords: list[Keyword] = Field(min_length=1, max_length=MAX_KEYWORDS)
    mode: KeywordMode = KeywordMode.CONTAINS
    case_sensitive: bool = False


class RegexCondition(_Shape):
    """The text matches a pattern. Patterns are short and every match has a time limit, so a
    pattern that would take too long simply does not match (and is logged)."""

    type: Literal["regex"] = "regex"
    pattern: Annotated[str, StringConstraints(min_length=1, max_length=MAX_PATTERN_LENGTH)]
    case_sensitive: bool = False

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str) -> str:
        try:
            regex.compile(value)
        except regex.error as exc:
            raise ValueError(f"not a valid pattern: {exc}") from exc
        return value


class Weekday(StrEnum):
    MON = "mon"
    TUE = "tue"
    WED = "wed"
    THU = "thu"
    FRI = "fri"
    SAT = "sat"
    SUN = "sun"


WEEKDAY_ORDER = (
    Weekday.MON,
    Weekday.TUE,
    Weekday.WED,
    Weekday.THU,
    Weekday.FRI,
    Weekday.SAT,
    Weekday.SUN,
)

_CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class OpeningWindow(_Shape):
    """Open from ``start`` to ``end`` (24-hour "HH:MM", local time) on these days. An end
    earlier than the start runs past midnight into the next day ("22:00" to "06:00")."""

    days: list[Weekday] = Field(min_length=1, max_length=7)
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, value: str) -> str:
        if not _CLOCK.match(value):
            raise ValueError("use 24-hour HH:MM")
        return value

    @model_validator(mode="after")
    def _not_empty(self) -> OpeningWindow:
        if self.start == self.end:
            raise ValueError("start and end must differ")
        return self

    def start_time(self) -> time:
        return time.fromisoformat(self.start)

    def end_time(self) -> time:
        return time.fromisoformat(self.end)


class BusinessHoursCondition(_Shape):
    """The message arrived inside (or, with ``inside: false``, outside) opening hours."""

    type: Literal["business_hours"] = "business_hours"
    timezone: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    windows: list[OpeningWindow] = Field(min_length=1, max_length=MAX_SCHEDULE_WINDOWS)
    inside: bool = True

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("unknown time zone (use an IANA name like Asia/Karachi)") from exc
        return value


class TagMatch(StrEnum):
    ANY = "any"
    ALL = "all"
    NONE = "none"


class ContactTagsCondition(_Shape):
    """The customer's contact has any / all / none of these tags."""

    type: Literal["contact_tags"] = "contact_tags"
    tag_ids: list[UUID] = Field(min_length=1, max_length=MAX_TAGS)
    match: TagMatch = TagMatch.ANY


class FirstMessageCondition(_Shape):
    """This is (or, with ``value: false``, is not) the customer's first message in this
    conversation."""

    type: Literal["first_message"] = "first_message"
    value: bool = True


class MessageTypeCondition(_Shape):
    """The customer sent one of these kinds of message (text, image, document, ...)."""

    type: Literal["message_type"] = "message_type"
    message_types: list[Annotated[str, StringConstraints(min_length=1, max_length=32)]] = Field(
        min_length=1, max_length=12
    )


Condition = Annotated[
    KeywordCondition
    | RegexCondition
    | BusinessHoursCondition
    | ContactTagsCondition
    | FirstMessageCondition
    | MessageTypeCondition,
    Field(discriminator="type"),
]

# Conditions that read the customer's message. A "no reply" rule has no message to read.
MESSAGE_CONDITION_TYPES = frozenset({"keywords", "regex", "message_type"})


# --- actions -------------------------------------------------------------------------------------


class ReplyTextAction(_Shape):
    """Reply with free text. Only possible inside the 24-hour customer-service window; outside
    it the action fails (``window_closed``) and nothing is sent."""

    type: Literal["reply_text"] = "reply_text"
    text: Annotated[str, StringConstraints(min_length=1, max_length=4096)]


class ReplyTemplateAction(_Shape):
    """Reply with an approved template (works outside the window too)."""

    type: Literal["reply_template"] = "reply_template"
    template_id: UUID
    body_parameters: list[TemplateParameter] = Field(
        default_factory=list, max_length=MAX_TEMPLATE_PARAMETERS
    )


class AssignTeamAction(_Shape):
    type: Literal["assign_team"] = "assign_team"
    team_id: UUID


class AssignUserAction(_Shape):
    type: Literal["assign_user"] = "assign_user"
    user_id: UUID


class AddTagsAction(_Shape):
    type: Literal["add_tags"] = "add_tags"
    tag_ids: list[UUID] = Field(min_length=1, max_length=MAX_TAGS)


class AddNoteAction(_Shape):
    """An internal note on the conversation. Customers never see notes."""

    type: Literal["add_note"] = "add_note"
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class NotifyAction(_Shape):
    """Ask for a notification to these people or teams. The notification centre arrives in
    Phase 9; until then the request is recorded (and visible in the execution log)."""

    type: Literal["notify"] = "notify"
    user_ids: list[UUID] = Field(default_factory=list, max_length=20)
    team_ids: list[UUID] = Field(default_factory=list, max_length=10)
    message: Annotated[str, StringConstraints(min_length=1, max_length=500)]

    @model_validator(mode="after")
    def _someone(self) -> NotifyAction:
        if not self.user_ids and not self.team_ids:
            raise ValueError("name at least one user or team to notify")
        return self


Action = Annotated[
    ReplyTextAction
    | ReplyTemplateAction
    | AssignTeamAction
    | AssignUserAction
    | AddTagsAction
    | AddNoteAction
    | NotifyAction,
    Field(discriminator="type"),
]

REPLY_ACTION_TYPES = frozenset({"reply_text", "reply_template"})


class RuleDefinition(_Shape):
    """Every condition must hold (AND). Actions run in order."""

    schema_version: Literal[1] = 1
    conditions: list[Condition] = Field(default_factory=list, max_length=MAX_CONDITIONS)
    actions: list[Action] = Field(min_length=1, max_length=MAX_ACTIONS)

    @model_validator(mode="after")
    def _one_reply_at_most(self) -> RuleDefinition:
        # Two replies in one run would send the customer two messages for one of theirs.
        if sum(1 for action in self.actions if action.type in REPLY_ACTION_TYPES) > 1:
            raise ValueError("a rule can send at most one reply")
        if sum(1 for action in self.actions if action.type == "assign_team") > 1:
            raise ValueError("a rule can assign one team at most")
        if sum(1 for action in self.actions if action.type == "assign_user") > 1:
            raise ValueError("a rule can assign one person at most")
        return self

    def has_message_conditions(self) -> bool:
        return any(condition.type in MESSAGE_CONDITION_TYPES for condition in self.conditions)

    def sends_reply(self) -> bool:
        return any(action.type in REPLY_ACTION_TYPES for action in self.actions)
