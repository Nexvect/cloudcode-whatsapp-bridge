"""Running rules (spec section 12): pick the first matching rule, check the safety rules, run
its actions, and record everything.

    customer message ─▶ messaging.message_received (outbox) ─▶ automation queue
        lock conversation ─▶ rules for this trigger + number, by priority
        ─▶ first live match ─▶ execution row (unique per event) ─▶ safety checks ─▶ actions
    beat (every minute) ─▶ "no reply" rules ─▶ conversations waiting too long ─▶ same path

Safety, in the order it is checked:

* **Exactly once per event.** ``automation_executions`` is unique per ``event_key``. The
  execution row, every action's effect (a queued reply, an assignment, a tag) and the action
  logs commit in ONE transaction, so a crash leaves nothing half done and a re-delivered event
  finds its row and stops. A reply only goes as far as QUEUED here; the outbound worker sends it.
* **No loops.** Only messages a customer sent start a run. Our own sends (automation, agents,
  bulk), Coexistence echoes and imported history never do.
* **Manual takeover.** While a person has taken a conversation over, matching runs are
  recorded as SKIPPED (``manual_takeover``) and do nothing at all.
* **Cooldown.** A rule that acted on a conversation does not act on it again for
  ``cooldown_seconds``. A conversation also gets at most
  ``automation_max_runs_per_conversation_hour`` runs an hour from all rules together.
* **At most ``MAX_ACTIONS`` actions** per rule (checked when the rule is saved).
* **A failed reply is not an answer.** A "no reply" rule looks for outbound messages that are
  on their way or arrived; rejected, abandoned or failed sends do not count.
* **Dry run.** A dry-run rule that matches records what it would have done and does nothing.
  It does not stop the rules below it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, TransientError
from app.core.logging import get_logger
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure import outbox
from app.modules.automation import conversation_ops
from app.modules.automation.definition import (
    Action,
    AddNoteAction,
    AddTagsAction,
    AssignTeamAction,
    AssignUserAction,
    NotifyAction,
    ReplyTemplateAction,
    ReplyTextAction,
    RuleDefinition,
)
from app.modules.automation.events import NOTIFICATION_REQUESTED
from app.modules.automation.matching import MatchInput, evaluate
from app.modules.automation.models import (
    ActionOutcome,
    AutomationActionLog,
    AutomationExecution,
    AutomationRule,
    ExecutionStatus,
    RuleStatus,
    RuleTrigger,
)
from app.modules.automation.service import listening_rules, rule_numbers, triggers_for_message
from app.modules.contacts import add_tags, contact_tag_ids, existing_tag_ids
from app.modules.messaging import (
    ConversationFacts,
    inbound_facts,
    is_answered_since,
    lock_conversation_facts,
    unanswered_conversations,
)
from app.modules.whatsapp_accounts import CredentialVault

logger = get_logger(__name__)

# Runs that did something count toward cooldowns and the hourly limit; skipped and dry runs
# do not.
_ACTING = (ExecutionStatus.SUCCEEDED, ExecutionStatus.PARTIALLY_FAILED, ExecutionStatus.FAILED)
NO_REPLY_LOOKBACK = timedelta(hours=24)  # a customer waiting longer than this is not chased


@dataclass(frozen=True, slots=True)
class RunResult:
    executed: int = 0
    skipped: int = 0
    dry_runs: int = 0


@dataclass(frozen=True, slots=True)
class _Event:
    key: str
    trigger: RuleTrigger
    conversation: ConversationFacts
    message_id: UUID | None
    occurred_at: datetime


def _micros(moment: datetime) -> int:
    return int(moment.timestamp() * 1_000_000)


def _definition(rule: AutomationRule) -> RuleDefinition | None:
    try:
        return RuleDefinition.model_validate(rule.definition)
    except ValidationError:
        # Only possible if a stored rule predates a stricter schema. Never guess: skip it.
        logger.warning("automation.rule_definition_invalid", rule_id=str(rule.id))
        return None


class Engine:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        vault: CredentialVault,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self.session = session
        self.settings = settings
        self.vault = vault
        self.now = now

    # --- entry points --------------------------------------------------------------------------

    def on_message_received(
        self,
        organization_id: UUID,
        *,
        conversation_id: UUID,
        message_id: UUID,
        first_message: bool,
        reopened: bool,
    ) -> RunResult:
        """Evaluate message rules for one customer message. Commits once at the end."""
        bind_tenant(self.session, organization_id)
        conversation = lock_conversation_facts(self.session, organization_id, conversation_id)
        message = inbound_facts(self.session, organization_id, message_id)
        if conversation is None or message is None or not message.from_customer:
            self.session.rollback()
            return RunResult()
        triggers = triggers_for_message(opened=first_message, reopened=reopened)
        rules = listening_rules(
            self.session, organization_id, triggers, phone_number_id=conversation.phone_number_id
        )
        if not rules:
            self.session.rollback()
            return RunResult()
        facts = MatchInput(
            occurred_at=message.occurred_at,
            text=message.text,
            message_type=message.message_type,
            is_first_message=first_message,
            contact_tag_ids=contact_tag_ids(self.session, organization_id, conversation.contact_id),
        )
        executed = skipped = dry_runs = 0
        for rule in rules:
            definition = _definition(rule)
            if definition is None:
                continue
            evaluation = evaluate(definition, facts)
            if evaluation.timed_out:
                logger.warning("automation.pattern_timed_out", rule_id=str(rule.id))
            if not evaluation.matched:
                continue
            event = _Event(
                key=f"message:{message_id}",
                trigger=rule.trigger,
                conversation=conversation,
                message_id=message_id,
                occurred_at=message.occurred_at,
            )
            if rule.dry_run:
                if self._record_dry_run(organization_id, rule, definition, event):
                    dry_runs += 1
                continue
            status = self._execute(organization_id, rule, definition, event)
            if status is ExecutionStatus.SKIPPED:
                skipped += 1
            elif status is not None:
                executed += 1
            break  # first match wins, whether it acted or was held back
        self.session.commit()
        return RunResult(executed=executed, skipped=skipped, dry_runs=dry_runs)

    def check_no_reply(self, *, limit_per_rule: int = 200) -> RunResult:
        """Beat job: fire "no reply" rules for conversations waiting too long. Each
        conversation is handled (and committed) on its own."""
        with platform_scope(self.session):
            organization_ids = list(
                self.session.scalars(
                    select(AutomationRule.organization_id)
                    .where(
                        AutomationRule.status == RuleStatus.ACTIVE,
                        AutomationRule.trigger == RuleTrigger.NO_REPLY,
                    )
                    .distinct()
                )
            )
        self.session.commit()
        executed = skipped = dry_runs = 0
        for organization_id in organization_ids:
            result = self._no_reply_for_organization(organization_id, limit_per_rule)
            executed += result.executed
            skipped += result.skipped
            dry_runs += result.dry_runs
        return RunResult(executed=executed, skipped=skipped, dry_runs=dry_runs)

    # --- "no reply" ----------------------------------------------------------------------------

    def _no_reply_for_organization(self, organization_id: UUID, limit: int) -> RunResult:
        bind_tenant(self.session, organization_id)
        rules = listening_rules(
            self.session, organization_id, [RuleTrigger.NO_REPLY], phone_number_id=None
        )
        numbers = rule_numbers(self.session, organization_id, (rule.id for rule in rules))
        plans: list[tuple[UUID, list[tuple[UUID, datetime]]]] = []
        now = self.now()
        for rule in rules:
            waited = timedelta(minutes=rule.no_reply_minutes or 0)
            candidates = unanswered_conversations(
                self.session,
                organization_id,
                waiting_since_before=now - waited,
                waiting_since_after=now - waited - NO_REPLY_LOOKBACK,
                phone_number_ids=numbers[rule.id] or None,
                limit=limit,
            )
            plans.append((rule.id, candidates))
        self.session.commit()

        executed = skipped = dry_runs = 0
        for rule_id, candidates in plans:
            for conversation_id, waiting_since in candidates:
                outcome = self._no_reply_one(
                    organization_id, rule_id, conversation_id, waiting_since
                )
                if outcome is ExecutionStatus.DRY_RUN:
                    dry_runs += 1
                elif outcome is ExecutionStatus.SKIPPED:
                    skipped += 1
                elif outcome is not None:
                    executed += 1
        return RunResult(executed=executed, skipped=skipped, dry_runs=dry_runs)

    def _no_reply_one(
        self, organization_id: UUID, rule_id: UUID, conversation_id: UUID, waiting_since: datetime
    ) -> ExecutionStatus | None:
        bind_tenant(self.session, organization_id)
        conversation = lock_conversation_facts(self.session, organization_id, conversation_id)
        rule = self.session.scalars(
            select(AutomationRule).where(
                AutomationRule.organization_id == organization_id, AutomationRule.id == rule_id
            )
        ).one_or_none()
        # Re-check under the lock: the customer may have written again, or someone answered.
        if (
            conversation is None
            or rule is None
            or rule.status is not RuleStatus.ACTIVE
            or conversation.last_inbound_at != waiting_since
            or is_answered_since(self.session, organization_id, conversation_id, waiting_since)
        ):
            self.session.rollback()
            return None
        definition = _definition(rule)
        if definition is None:
            self.session.rollback()
            return None
        facts = MatchInput(
            occurred_at=self.now(),
            contact_tag_ids=contact_tag_ids(self.session, organization_id, conversation.contact_id),
        )
        if not evaluate(definition, facts).matched:
            self.session.rollback()
            return None
        event = _Event(
            # One run per rule per waiting period: a new customer message starts a new period.
            key=f"no_reply:{rule.id}:{conversation_id}:{_micros(waiting_since)}",
            trigger=RuleTrigger.NO_REPLY,
            conversation=conversation,
            message_id=None,
            occurred_at=self.now(),
        )
        if rule.dry_run:
            status = (
                ExecutionStatus.DRY_RUN
                if self._record_dry_run(organization_id, rule, definition, event)
                else None
            )
        else:
            status = self._execute(organization_id, rule, definition, event)
        self.session.commit()
        return status

    # --- one run -------------------------------------------------------------------------------

    def _claim(
        self,
        organization_id: UUID,
        rule: AutomationRule,
        definition: RuleDefinition,
        event: _Event,
        *,
        key: str,
        status: ExecutionStatus,
        dry_run: bool,
    ) -> UUID | None:
        """Insert the execution row unless this event already has one."""
        return self.session.execute(
            insert(AutomationExecution)
            .values(
                organization_id=organization_id,
                rule_id=rule.id,
                rule_version=rule.version,
                trigger=event.trigger,
                event_key=key[:200],
                conversation_id=event.conversation.id,
                message_id=event.message_id,
                status=status,
                dry_run=dry_run,
                definition=definition.model_dump(mode="json"),
                started_at=self.now(),
            )
            .on_conflict_do_nothing(index_elements=["organization_id", "event_key"])
            .returning(AutomationExecution.id)
        ).scalar_one_or_none()

    def _record_dry_run(
        self,
        organization_id: UUID,
        rule: AutomationRule,
        definition: RuleDefinition,
        event: _Event,
    ) -> bool:
        execution_id = self._claim(
            organization_id,
            rule,
            definition,
            event,
            key=f"{event.key}:dry_run:{rule.id}",
            status=ExecutionStatus.DRY_RUN,
            dry_run=True,
        )
        if execution_id is None:
            return False
        for position, action in enumerate(definition.actions):
            self._log(organization_id, execution_id, position, action, ActionOutcome.DRY_RUN)
        self._finish(organization_id, execution_id, ExecutionStatus.DRY_RUN, None)
        return True

    def _skip_reason(
        self, organization_id: UUID, rule: AutomationRule, event: _Event
    ) -> str | None:
        if not event.conversation.automation_active:
            return "manual_takeover"
        now = self.now()
        if rule.cooldown_seconds:
            recent = self.session.scalar(
                select(func.count())
                .select_from(AutomationExecution)
                .where(
                    AutomationExecution.organization_id == organization_id,
                    AutomationExecution.conversation_id == event.conversation.id,
                    AutomationExecution.rule_id == rule.id,
                    AutomationExecution.status.in_(_ACTING),
                    AutomationExecution.started_at > now - timedelta(seconds=rule.cooldown_seconds),
                )
            )
            if recent:
                return "cooldown"
        last_hour = self.session.scalar(
            select(func.count())
            .select_from(AutomationExecution)
            .where(
                AutomationExecution.organization_id == organization_id,
                AutomationExecution.conversation_id == event.conversation.id,
                AutomationExecution.status.in_(_ACTING),
                AutomationExecution.started_at > now - timedelta(hours=1),
            )
        )
        if (last_hour or 0) >= self.settings.automation_max_runs_per_conversation_hour:
            return "conversation_hourly_limit"
        return None

    def _execute(
        self,
        organization_id: UUID,
        rule: AutomationRule,
        definition: RuleDefinition,
        event: _Event,
    ) -> ExecutionStatus | None:
        """Returns the run's status, or None if this event already ran."""
        reason = self._skip_reason(organization_id, rule, event)
        execution_id = self._claim(
            organization_id,
            rule,
            definition,
            event,
            key=event.key,
            status=ExecutionStatus.SKIPPED,
            dry_run=False,
        )
        if execution_id is None:
            return None
        if reason is not None:
            self._finish(organization_id, execution_id, ExecutionStatus.SKIPPED, reason)
            logger.info("automation.run_skipped", rule_id=str(rule.id), reason=reason)
            return ExecutionStatus.SKIPPED

        worked = failed = 0
        for position, action in enumerate(definition.actions):
            outcome, result, error = self._run_action(
                organization_id, execution_id, position, action, event
            )
            self._log(organization_id, execution_id, position, action, outcome, result, error)
            if outcome is ActionOutcome.FAILED:
                failed += 1
            else:
                worked += 1
        if failed == 0:
            status = ExecutionStatus.SUCCEEDED
        elif worked == 0:
            status = ExecutionStatus.FAILED
        else:
            status = ExecutionStatus.PARTIALLY_FAILED
        self._finish(organization_id, execution_id, status, None)
        logger.info(
            "automation.run_finished", rule_id=str(rule.id), status=status.value, failed=failed
        )
        return status

    def _finish(
        self,
        organization_id: UUID,
        execution_id: UUID,
        status: ExecutionStatus,
        skip_reason: str | None,
    ) -> None:
        execution = self.session.scalars(
            select(AutomationExecution).where(
                AutomationExecution.organization_id == organization_id,
                AutomationExecution.id == execution_id,
            )
        ).one()
        execution.status = status
        execution.skip_reason = skip_reason
        execution.finished_at = self.now()
        self.session.flush()

    def _log(
        self,
        organization_id: UUID,
        execution_id: UUID,
        position: int,
        action: Action,
        outcome: ActionOutcome,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> None:
        self.session.add(
            AutomationActionLog(
                organization_id=organization_id,
                execution_id=execution_id,
                position=position,
                action_type=action.type,
                outcome=outcome,
                result=result,
                error_code=error_code,
                recorded_at=self.now(),
            )
        )

    # --- actions -------------------------------------------------------------------------------

    def _run_action(
        self,
        organization_id: UUID,
        execution_id: UUID,
        position: int,
        action: Action,
        event: _Event,
    ) -> tuple[ActionOutcome, dict[str, Any] | None, str | None]:
        """Each action runs in a savepoint: a failed one is rolled back on its own and the
        others still run."""
        try:
            with self.session.begin_nested():
                outcome, result = self._apply(
                    organization_id, execution_id, position, action, event
                )
        except TransientError:
            raise  # retry the whole run later: nothing of it is saved
        except AppError as exc:
            reason = exc.details.get("reason") if isinstance(exc.details, dict) else None
            code = str(reason or exc.code).lower()[:64]
            logger.info("automation.action_failed", action=action.type, error=code)
            return ActionOutcome.FAILED, None, code
        return outcome, result, None

    def _apply(  # one branch per action type reads best
        self,
        organization_id: UUID,
        execution_id: UUID,
        position: int,
        action: Action,
        event: _Event,
    ) -> tuple[ActionOutcome, dict[str, Any] | None]:
        conversation = event.conversation
        if isinstance(action, ReplyTextAction | ReplyTemplateAction):
            message_id = conversation_ops.reply(
                self.session,
                self.settings,
                self.vault,
                organization_id,
                conversation.id,
                action,
                correlation_key=f"automation:{execution_id}:{position}",
            )
            return ActionOutcome.SUCCEEDED, {"message_id": str(message_id)}
        if isinstance(action, AssignTeamAction):
            changed = conversation_ops.assign_team(
                self.session, organization_id, conversation.id, action.team_id
            )
            return (ActionOutcome.SUCCEEDED if changed else ActionOutcome.SKIPPED), {
                "team_id": str(action.team_id)
            }
        if isinstance(action, AssignUserAction):
            changed = conversation_ops.assign_user(
                self.session, organization_id, conversation.id, action.user_id
            )
            return (ActionOutcome.SUCCEEDED if changed else ActionOutcome.SKIPPED), {
                "user_id": str(action.user_id)
            }
        if isinstance(action, AddTagsAction):
            usable = existing_tag_ids(self.session, organization_id, set(action.tag_ids))
            if not usable:
                raise conversation_ops.ActionNotPossibleError(details={"reason": "tag_not_found"})
            added = add_tags(self.session, organization_id, conversation.contact_id, usable)
            return (ActionOutcome.SUCCEEDED if added else ActionOutcome.SKIPPED), {"added": added}
        if isinstance(action, AddNoteAction):
            note_id = conversation_ops.add_note(
                self.session, organization_id, conversation.id, action.text
            )
            return ActionOutcome.SUCCEEDED, {"note_id": str(note_id)}
        if isinstance(action, NotifyAction):
            outbox.add_event(
                self.session,
                event_type=NOTIFICATION_REQUESTED,
                aggregate_type="automation_execution",
                aggregate_id=execution_id,
                organization_id=organization_id,
                payload={
                    "execution_id": str(execution_id),
                    "conversation_id": str(conversation.id),
                    "user_ids": [str(user_id) for user_id in action.user_ids],
                    "team_ids": [str(team_id) for team_id in action.team_ids],
                    "message": action.message,
                },
            )
            return ActionOutcome.SUCCEEDED, {
                "users": len(action.user_ids),
                "teams": len(action.team_ids),
            }
        raise AssertionError(f"unhandled action {action!r}")  # pragma: no cover
