"""API shapes for automation rules, the dry-run test panel and the execution log."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.automation.definition import Action, RuleDefinition
from app.modules.automation.models import (
    ActionOutcome,
    ExecutionStatus,
    RuleStatus,
    RuleTrigger,
)

MAX_RULE_NUMBERS = 50

RuleName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
NoReplyMinutes = Annotated[int, Field(ge=1, le=10080)]
CooldownSeconds = Annotated[int, Field(ge=0, le=86400)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RuleCreate(_Input):
    name: RuleName
    description: Description | None = None
    trigger: RuleTrigger
    no_reply_minutes: NoReplyMinutes | None = Field(
        default=None, description="Required for the no_reply trigger, and only for it."
    )
    phone_number_ids: list[UUID] = Field(
        default_factory=list,
        max_length=MAX_RULE_NUMBERS,
        description="Sender numbers this rule listens on. Empty means every number.",
    )
    enabled: bool = True
    dry_run: bool = Field(
        default=False,
        description="Record what the rule would do without doing it. A dry-run match does not "
        "stop the rules below it.",
    )
    cooldown_seconds: CooldownSeconds = 600
    priority: int | None = Field(
        default=None, ge=0, le=1_000_000, description="Lower runs first. Default: last."
    )
    definition: RuleDefinition


class RuleUpdate(_Input):
    """Send only what changes, plus the ``version`` you last read."""

    version: int = Field(ge=1)
    name: RuleName | None = None
    description: Description | None = None
    no_reply_minutes: NoReplyMinutes | None = None
    phone_number_ids: list[UUID] | None = Field(default=None, max_length=MAX_RULE_NUMBERS)
    enabled: bool | None = None
    dry_run: bool | None = None
    cooldown_seconds: CooldownSeconds | None = None
    definition: RuleDefinition | None = None


class RuleRead(BaseModel):
    id: UUID
    name: str
    description: str | None
    status: RuleStatus
    trigger: RuleTrigger
    no_reply_minutes: int | None
    phone_number_ids: list[UUID]
    dry_run: bool
    cooldown_seconds: int
    priority: int
    definition: RuleDefinition
    version: int
    created_by_user_id: UUID | None
    updated_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime


class RuleReorder(_Input):
    rule_ids: list[UUID] = Field(
        min_length=1,
        max_length=1000,
        description="Every rule that is not deleted, in the new order (first runs first).",
    )

    @model_validator(mode="after")
    def _unique(self) -> RuleReorder:
        if len(set(self.rule_ids)) != len(self.rule_ids):
            raise ValueError("a rule is listed twice")
        return self


# --- dry-run test panel --------------------------------------------------------------------------


class RuleTestRequest(_Input):
    """A made-up event. Nothing is stored or sent; the answer says which rule would run."""

    trigger: RuleTrigger = RuleTrigger.MESSAGE_RECEIVED
    phone_number_id: UUID | None = Field(
        default=None, description="The sender number the message arrived on. Empty: any."
    )
    text: Annotated[str, StringConstraints(max_length=4096)] | None = None
    message_type: Annotated[str, StringConstraints(min_length=1, max_length=32)] = "text"
    contact_tag_ids: list[UUID] = Field(default_factory=list, max_length=50)
    first_message: bool = False
    conversation_reopened: bool = False
    at: datetime | None = Field(default=None, description="When it happens. Default: now.")
    no_reply_minutes: int | None = Field(
        default=None,
        ge=0,
        le=100_000,
        description="For the no_reply trigger: how long the customer has been waiting.",
    )


class ConditionCheckRead(BaseModel):
    type: str
    matched: bool
    note: str | None


class RuleTestRuleResult(BaseModel):
    rule_id: UUID
    name: str
    priority: int
    dry_run: bool
    listens: bool = Field(description="The rule's trigger and sender numbers fit this event.")
    matched: bool
    checks: list[ConditionCheckRead]


class RuleTestResult(BaseModel):
    matched_rule_id: UUID | None = Field(
        description="The rule that would act (first match wins). Empty: no rule acts, and the "
        "conversation keeps its default team routing."
    )
    actions: list[Action]
    dry_run_rule_ids: list[UUID] = Field(
        description="Rules in dry-run mode that would record a match."
    )
    rules: list[RuleTestRuleResult]
    not_checked: list[str] = Field(
        description="Safety checks this panel cannot know about for a made-up event."
    )


# --- execution log -------------------------------------------------------------------------------


class ActionLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    action_type: str
    outcome: ActionOutcome
    result: dict[str, Any] | None
    error_code: str | None
    recorded_at: datetime


class ExecutionRead(BaseModel):
    id: UUID
    rule_id: UUID
    rule_name: str | None
    rule_version: int
    trigger: RuleTrigger
    conversation_id: UUID
    message_id: UUID | None
    status: ExecutionStatus
    skip_reason: str | None
    dry_run: bool
    started_at: datetime
    finished_at: datetime | None
    actions: list[ActionLogRead]
