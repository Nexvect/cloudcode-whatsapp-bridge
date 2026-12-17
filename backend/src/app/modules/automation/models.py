"""Automation rules and what they did (spec section 12).

    automation_rules          one rule: trigger, priority, conditions + actions as checked JSON
    automation_rule_numbers   the sender numbers a rule listens on (none = every number)
    automation_executions     one row per rule run (or skipped run), unique per event
    automation_action_logs    one row per action of a run, with its outcome

``automation_executions.event_key`` is unique per organization. It is built from the event
that caused the run (the customer's message, or the waiting period for a "no reply" rule), so
a re-delivered event finds its row and runs nothing a second time.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class RuleStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"
    ARCHIVED = "archived"  # "deleted": kept because executions point at it


class RuleTrigger(StrEnum):
    MESSAGE_RECEIVED = "message_received"  # every customer message
    CONVERSATION_OPENED = "conversation_opened"  # the first message of a new conversation
    CONVERSATION_REOPENED = "conversation_reopened"  # a message that reopened a resolved one
    NO_REPLY = "no_reply"  # the customer has waited N minutes without an answer


class ExecutionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    PARTIALLY_FAILED = "partially_failed"  # at least one action failed, at least one worked
    FAILED = "failed"  # every action failed
    SKIPPED = "skipped"  # matched, but a safety rule stopped it (see skip_reason)
    DRY_RUN = "dry_run"  # matched a rule in dry-run mode: recorded, nothing done


class ActionOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"  # not needed (already assigned, tag already there)
    DRY_RUN = "dry_run"  # would have run


class AutomationRule(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "automation_rules"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        CheckConstraint(
            "(trigger = 'no_reply') = (no_reply_minutes IS NOT NULL)",
            name="no_reply_minutes_only_for_no_reply",
        ),
        CheckConstraint(
            "no_reply_minutes IS NULL OR no_reply_minutes BETWEEN 1 AND 10080",
            name="no_reply_minutes_range",
        ),
        CheckConstraint("cooldown_seconds BETWEEN 0 AND 86400", name="cooldown_range"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_automation_rules_org_trigger_priority", "organization_id", "trigger", "priority"),
    )

    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[RuleStatus] = mapped_column(
        str_enum_column_type(RuleStatus, "automation_rule_status"), default=RuleStatus.ACTIVE
    )
    trigger: Mapped[RuleTrigger] = mapped_column(
        str_enum_column_type(RuleTrigger, "automation_rule_trigger")
    )
    no_reply_minutes: Mapped[int | None]
    # Lower runs first. Gaps are fine; reordering rewrites them as 10, 20, 30, ...
    priority: Mapped[int]
    # The same rule does not run again on the same conversation within this many seconds.
    cooldown_seconds: Mapped[int] = mapped_column(default=600, server_default="600")
    # Matches are recorded with what would have happened, and nothing is done.
    dry_run: Mapped[bool] = mapped_column(default=False, server_default="false")
    # Checked by definition.RuleDefinition on every write; never executed as code.
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    schema_version: Mapped[int] = mapped_column(SmallInteger, default=1, server_default="1")
    # Bumped on every change; executions record which version ran. Also used to refuse an
    # edit based on an old copy (optimistic locking).
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    archived_at: Mapped[datetime | None]


class AutomationRuleNumber(TenantMixin, Base):
    __tablename__ = "automation_rule_numbers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["rule_id", "organization_id"],
            ["automation_rules.id", "automation_rules.organization_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["phone_number_id", "organization_id"],
            ["meta_phone_numbers.id", "meta_phone_numbers.organization_id"],
            ondelete="CASCADE",
        ),
    )

    rule_id: Mapped[UUID] = mapped_column(primary_key=True)
    phone_number_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)


class AutomationExecution(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "automation_executions"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),
        UniqueConstraint("organization_id", "event_key"),
        ForeignKeyConstraint(
            ["rule_id", "organization_id"],
            ["automation_rules.id", "automation_rules.organization_id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["conversation_id", "organization_id"],
            ["conversations.id", "conversations.organization_id"],
            ondelete="CASCADE",
        ),
        Index("ix_automation_executions_org_started", "organization_id", "started_at"),
        Index(
            "ix_automation_executions_conversation_rule",
            "organization_id",
            "conversation_id",
            "rule_id",
            "started_at",
        ),
        Index("ix_automation_executions_rule_started", "organization_id", "rule_id", "started_at"),
    )

    rule_id: Mapped[UUID]
    rule_version: Mapped[int]
    trigger: Mapped[RuleTrigger] = mapped_column(
        str_enum_column_type(RuleTrigger, "automation_execution_trigger")
    )
    event_key: Mapped[str] = mapped_column(String(200))
    conversation_id: Mapped[UUID]
    message_id: Mapped[UUID | None]  # the customer message that triggered it, if any
    status: Mapped[ExecutionStatus] = mapped_column(
        str_enum_column_type(ExecutionStatus, "automation_execution_status")
    )
    skip_reason: Mapped[str | None] = mapped_column(String(64))
    dry_run: Mapped[bool] = mapped_column(default=False, server_default="false")
    # The rule's definition at the time, so the log shows what actually ran.
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Set explicitly (not now()): rows created in one transaction would tie otherwise.
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]


class AutomationActionLog(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "automation_action_logs"
    __table_args__ = (
        UniqueConstraint("execution_id", "position"),
        ForeignKeyConstraint(
            ["execution_id", "organization_id"],
            ["automation_executions.id", "automation_executions.organization_id"],
            ondelete="CASCADE",
        ),
    )

    execution_id: Mapped[UUID] = mapped_column(index=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    action_type: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[ActionOutcome] = mapped_column(
        str_enum_column_type(ActionOutcome, "automation_action_outcome")
    )
    # Never customer content: IDs and counts only (the sent message's ID, a tag count).
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(64))
    recorded_at: Mapped[datetime]
