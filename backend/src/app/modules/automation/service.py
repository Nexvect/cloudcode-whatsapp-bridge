"""Managing rules, the dry-run test panel, and reading the execution log.

Rules are checked twice before they are saved: their shape (``definition.RuleDefinition``) and
what they point at (sender numbers, teams, people, tags and templates must belong to this
organization). The engine checks again when it acts, because a team can be archived or a
template rejected after the rule was saved.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.orm import Session

from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.infrastructure.audit import AuditActor, record_audit
from app.modules.automation.definition import (
    MESSAGE_CONDITION_TYPES,
    AddTagsAction,
    AssignTeamAction,
    AssignUserAction,
    ContactTagsCondition,
    NotifyAction,
    ReplyTemplateAction,
    RuleDefinition,
)
from app.modules.automation.exceptions import (
    ExecutionNotFoundError,
    ReorderMismatchError,
    RuleArchivedError,
    RuleInvalidError,
    RuleNotFoundError,
    RuleVersionConflictError,
)
from app.modules.automation.matching import MatchInput, evaluate
from app.modules.automation.models import (
    AutomationActionLog,
    AutomationExecution,
    AutomationRule,
    AutomationRuleNumber,
    ExecutionStatus,
    RuleStatus,
    RuleTrigger,
)
from app.modules.automation.schemas import (
    ActionLogRead,
    ConditionCheckRead,
    ExecutionRead,
    RuleCreate,
    RuleRead,
    RuleReorder,
    RuleTestRequest,
    RuleTestResult,
    RuleTestRuleResult,
    RuleUpdate,
)
from app.modules.contacts import existing_tag_ids
from app.modules.identity import is_organization_member
from app.modules.teams import active_team_ids
from app.modules.whatsapp_accounts import existing_template_ids, phone_number_ids_for

PRIORITY_STEP = 10

# What the test panel cannot know for a made-up event; the engine checks these for real ones.
NOT_CHECKED_BY_TEST = [
    "manual_takeover",
    "cooldown",
    "conversation_hourly_limit",
    "customer_service_window",
    "sender_number_state",
]

# Which rule triggers an inbound customer message can fire. A message that opens a new
# conversation also counts as "received"; so does one that reopens a resolved conversation.
MESSAGE_TRIGGERS = frozenset(
    {
        RuleTrigger.MESSAGE_RECEIVED,
        RuleTrigger.CONVERSATION_OPENED,
        RuleTrigger.CONVERSATION_REOPENED,
    }
)


def triggers_for_message(*, opened: bool, reopened: bool) -> frozenset[RuleTrigger]:
    triggers = {RuleTrigger.MESSAGE_RECEIVED}
    if opened:
        triggers.add(RuleTrigger.CONVERSATION_OPENED)
    if reopened:
        triggers.add(RuleTrigger.CONVERSATION_REOPENED)
    return frozenset(triggers)


def rule_numbers(
    session: Session, organization_id: UUID, rule_ids: Iterable[UUID]
) -> dict[UUID, set[UUID]]:
    ids = set(rule_ids)
    found: dict[UUID, set[UUID]] = {rule_id: set() for rule_id in ids}
    if not ids:
        return found
    for rule_id, phone_number_id in session.execute(
        select(AutomationRuleNumber.rule_id, AutomationRuleNumber.phone_number_id).where(
            AutomationRuleNumber.organization_id == organization_id,
            AutomationRuleNumber.rule_id.in_(ids),
        )
    ):
        found[rule_id].add(phone_number_id)
    return found


def listening_rules(
    session: Session,
    organization_id: UUID,
    triggers: Iterable[RuleTrigger],
    *,
    phone_number_id: UUID | None,
) -> list[AutomationRule]:
    """Active rules for these triggers that listen on this number, in priority order."""
    rules = list(
        session.scalars(
            select(AutomationRule)
            .where(
                AutomationRule.organization_id == organization_id,
                AutomationRule.status == RuleStatus.ACTIVE,
                AutomationRule.trigger.in_(list(triggers)),
            )
            .order_by(AutomationRule.priority, AutomationRule.id)
        )
    )
    numbers = rule_numbers(session, organization_id, (rule.id for rule in rules))
    return [
        rule
        for rule in rules
        if not numbers[rule.id] or phone_number_id is None or phone_number_id in numbers[rule.id]
    ]


def _references(definition: RuleDefinition) -> dict[str, set[UUID]]:
    found: dict[str, set[UUID]] = {
        "teams": set(),
        "users": set(),
        "tags": set(),
        "templates": set(),
    }
    for condition in definition.conditions:
        if isinstance(condition, ContactTagsCondition):
            found["tags"].update(condition.tag_ids)
    for action in definition.actions:
        if isinstance(action, AssignTeamAction):
            found["teams"].add(action.team_id)
        elif isinstance(action, AssignUserAction):
            found["users"].add(action.user_id)
        elif isinstance(action, AddTagsAction):
            found["tags"].update(action.tag_ids)
        elif isinstance(action, ReplyTemplateAction):
            found["templates"].add(action.template_id)
        elif isinstance(action, NotifyAction):
            found["users"].update(action.user_ids)
            found["teams"].update(action.team_ids)
    return found


class AutomationService:
    def __init__(self, session: Session, organization_id: UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    # --- helpers -------------------------------------------------------------------------------

    def _rule(self, rule_id: UUID, *, lock: bool = False) -> AutomationRule:
        query = select(AutomationRule).where(
            AutomationRule.organization_id == self.organization_id, AutomationRule.id == rule_id
        )
        if lock:
            query = query.with_for_update()
        rule = self.session.scalars(query).one_or_none()
        if rule is None or rule.status is RuleStatus.ARCHIVED:
            raise RuleNotFoundError
        return rule

    def _read(self, rule: AutomationRule, numbers: set[UUID]) -> RuleRead:
        return RuleRead(
            id=rule.id,
            name=rule.name,
            description=rule.description,
            status=rule.status,
            trigger=rule.trigger,
            no_reply_minutes=rule.no_reply_minutes,
            phone_number_ids=sorted(numbers, key=str),
            dry_run=rule.dry_run,
            cooldown_seconds=rule.cooldown_seconds,
            priority=rule.priority,
            definition=RuleDefinition.model_validate(rule.definition),
            version=rule.version,
            created_by_user_id=rule.created_by_user_id,
            updated_by_user_id=rule.updated_by_user_id,
            created_at=rule.created_at,
            updated_at=rule.updated_at,
        )

    def _check(
        self,
        trigger: RuleTrigger,
        no_reply_minutes: int | None,
        definition: RuleDefinition,
        phone_number_ids: Sequence[UUID],
    ) -> None:
        if (trigger is RuleTrigger.NO_REPLY) != (no_reply_minutes is not None):
            raise RuleInvalidError(details={"reason": "no_reply_minutes_mismatch"})
        if trigger is RuleTrigger.NO_REPLY:
            # There is no new message to read when nobody has answered.
            used = {condition.type for condition in definition.conditions}
            if used & (MESSAGE_CONDITION_TYPES | {"first_message"}):
                raise RuleInvalidError(
                    details={"reason": "condition_needs_message", "trigger": trigger.value}
                )
        org = self.organization_id
        if set(phone_number_ids) - set(phone_number_ids_for(self.session, org)):
            raise RuleInvalidError(details={"reason": "phone_number_not_found"})
        wanted = _references(definition)
        if wanted["teams"] - active_team_ids(self.session, org, wanted["teams"]):
            raise RuleInvalidError(details={"reason": "team_not_found"})
        for user_id in wanted["users"]:
            if not is_organization_member(self.session, org, user_id):
                raise RuleInvalidError(details={"reason": "user_not_found"})
        if wanted["tags"] - existing_tag_ids(self.session, org, wanted["tags"]):
            raise RuleInvalidError(details={"reason": "tag_not_found"})
        if wanted["templates"] - existing_template_ids(self.session, org, wanted["templates"]):
            raise RuleInvalidError(details={"reason": "template_not_found"})

    def _set_numbers(self, rule_id: UUID, phone_number_ids: Sequence[UUID]) -> None:
        self.session.execute(
            delete(AutomationRuleNumber).where(
                AutomationRuleNumber.organization_id == self.organization_id,
                AutomationRuleNumber.rule_id == rule_id,
            )
        )
        for phone_number_id in set(phone_number_ids):
            self.session.add(
                AutomationRuleNumber(
                    organization_id=self.organization_id,
                    rule_id=rule_id,
                    phone_number_id=phone_number_id,
                )
            )

    @staticmethod
    def _summary(rule: AutomationRule) -> dict[str, Any]:
        """Audit summary: what the rule does, never message text it would send."""
        definition = RuleDefinition.model_validate(rule.definition)
        return {
            "name": rule.name,
            "status": rule.status.value,
            "trigger": rule.trigger.value,
            "dry_run": rule.dry_run,
            "priority": rule.priority,
            "version": rule.version,
            "conditions": [condition.type for condition in definition.conditions],
            "actions": [action.type for action in definition.actions],
        }

    # --- rules ---------------------------------------------------------------------------------

    def list_rules(self, *, trigger: RuleTrigger | None = None) -> list[RuleRead]:
        query = select(AutomationRule).where(
            AutomationRule.organization_id == self.organization_id,
            AutomationRule.status != RuleStatus.ARCHIVED,
        )
        if trigger is not None:
            query = query.where(AutomationRule.trigger == trigger)
        rules = list(
            self.session.scalars(query.order_by(AutomationRule.priority, AutomationRule.id))
        )
        numbers = rule_numbers(self.session, self.organization_id, (rule.id for rule in rules))
        return [self._read(rule, numbers[rule.id]) for rule in rules]

    def get_rule(self, rule_id: UUID) -> RuleRead:
        rule = self._rule(rule_id)
        return self._read(
            rule, rule_numbers(self.session, self.organization_id, [rule.id])[rule.id]
        )

    def create_rule(self, body: RuleCreate, *, actor: AuditActor) -> RuleRead:
        self._check(body.trigger, body.no_reply_minutes, body.definition, body.phone_number_ids)
        priority = body.priority
        if priority is None:
            last = self.session.scalar(
                select(func.max(AutomationRule.priority)).where(
                    AutomationRule.organization_id == self.organization_id,
                    AutomationRule.status != RuleStatus.ARCHIVED,
                )
            )
            priority = (last or 0) + PRIORITY_STEP
        rule = AutomationRule(
            organization_id=self.organization_id,
            name=body.name,
            description=body.description or None,
            status=RuleStatus.ACTIVE if body.enabled else RuleStatus.DISABLED,
            trigger=body.trigger,
            no_reply_minutes=body.no_reply_minutes,
            priority=priority,
            cooldown_seconds=body.cooldown_seconds,
            dry_run=body.dry_run,
            definition=body.definition.model_dump(mode="json"),
            schema_version=body.definition.schema_version,
            version=1,
            created_by_user_id=actor.user_id,
            updated_by_user_id=actor.user_id,
        )
        self.session.add(rule)
        self.session.flush()
        self._set_numbers(rule.id, body.phone_number_ids)
        record_audit(
            self.session,
            actor=actor,
            action="automation.rule_created",
            organization_id=self.organization_id,
            entity_type="automation_rule",
            entity_id=rule.id,
            summary=self._summary(rule),
        )
        self.session.commit()
        return self.get_rule(rule.id)

    def update_rule(self, rule_id: UUID, body: RuleUpdate, *, actor: AuditActor) -> RuleRead:
        rule = self._rule(rule_id, lock=True)
        if body.version != rule.version:
            raise RuleVersionConflictError(details={"current_version": rule.version})
        before = self._summary(rule)
        changes = body.model_fields_set - {"version"}
        definition = body.definition or RuleDefinition.model_validate(rule.definition)
        no_reply_minutes = (
            body.no_reply_minutes if "no_reply_minutes" in changes else rule.no_reply_minutes
        )
        numbers = (
            body.phone_number_ids
            if body.phone_number_ids is not None
            else sorted(rule_numbers(self.session, self.organization_id, [rule.id])[rule.id])
        )
        self._check(rule.trigger, no_reply_minutes, definition, numbers)

        if body.name is not None:
            rule.name = body.name
        if "description" in changes:
            rule.description = body.description or None
        rule.no_reply_minutes = no_reply_minutes
        if body.enabled is not None:
            rule.status = RuleStatus.ACTIVE if body.enabled else RuleStatus.DISABLED
        if body.dry_run is not None:
            rule.dry_run = body.dry_run
        if body.cooldown_seconds is not None:
            rule.cooldown_seconds = body.cooldown_seconds
        if body.definition is not None:
            rule.definition = body.definition.model_dump(mode="json")
            rule.schema_version = body.definition.schema_version
        if body.phone_number_ids is not None:
            self._set_numbers(rule.id, body.phone_number_ids)
        rule.version += 1
        rule.updated_by_user_id = actor.user_id
        rule.updated_at = utcnow()
        record_audit(
            self.session,
            actor=actor,
            action="automation.rule_updated",
            organization_id=self.organization_id,
            entity_type="automation_rule",
            entity_id=rule.id,
            summary={"before": before, "after": self._summary(rule)},
        )
        self.session.commit()
        return self.get_rule(rule.id)

    def archive_rule(self, rule_id: UUID, *, actor: AuditActor) -> None:
        """ "Delete": the rule stops at once and disappears, but its executions keep pointing
        at it, so the log still says which rule acted."""
        rule = self._rule(rule_id, lock=True)
        if rule.status is RuleStatus.ARCHIVED:  # pragma: no cover  # _rule hides archived
            raise RuleArchivedError
        rule.status = RuleStatus.ARCHIVED
        rule.archived_at = utcnow()
        rule.version += 1
        rule.updated_by_user_id = actor.user_id
        record_audit(
            self.session,
            actor=actor,
            action="automation.rule_deleted",
            organization_id=self.organization_id,
            entity_type="automation_rule",
            entity_id=rule.id,
            summary={"name": rule.name},
        )
        self.session.commit()

    def reorder(self, body: RuleReorder, *, actor: AuditActor) -> list[RuleRead]:
        rules = {
            rule.id: rule
            for rule in self.session.scalars(
                select(AutomationRule)
                .where(
                    AutomationRule.organization_id == self.organization_id,
                    AutomationRule.status != RuleStatus.ARCHIVED,
                )
                .with_for_update()
            )
        }
        if set(rules) != set(body.rule_ids):
            raise ReorderMismatchError
        for index, rule_id in enumerate(body.rule_ids, start=1):
            rule = rules[rule_id]
            new_priority = index * PRIORITY_STEP
            if rule.priority != new_priority:
                rule.priority = new_priority
                rule.version += 1
                rule.updated_by_user_id = actor.user_id
        record_audit(
            self.session,
            actor=actor,
            action="automation.rules_reordered",
            organization_id=self.organization_id,
            entity_type="automation_rule",
            summary={"order": [str(rule_id) for rule_id in body.rule_ids]},
        )
        self.session.commit()
        return self.list_rules()

    # --- dry-run test panel --------------------------------------------------------------------

    def test(self, body: RuleTestRequest) -> RuleTestResult:
        """Run the real matcher on a made-up event. Nothing is stored, sent or changed."""
        at = body.at or utcnow()
        if body.trigger is RuleTrigger.NO_REPLY:
            triggers = frozenset({RuleTrigger.NO_REPLY})
            facts = MatchInput(occurred_at=at, contact_tag_ids=frozenset(body.contact_tag_ids))
        else:
            triggers = triggers_for_message(
                opened=body.first_message, reopened=body.conversation_reopened
            )
            facts = MatchInput(
                occurred_at=at,
                text=body.text,
                message_type=body.message_type,
                is_first_message=body.first_message,
                contact_tag_ids=frozenset(body.contact_tag_ids),
            )
        all_rules = list(
            self.session.scalars(
                select(AutomationRule)
                .where(
                    AutomationRule.organization_id == self.organization_id,
                    AutomationRule.status == RuleStatus.ACTIVE,
                )
                .order_by(AutomationRule.priority, AutomationRule.id)
            )
        )
        listening = {
            rule.id
            for rule in listening_rules(
                self.session, self.organization_id, triggers, phone_number_id=body.phone_number_id
            )
        }
        results: list[RuleTestRuleResult] = []
        matched_rule: AutomationRule | None = None
        dry_runs: list[UUID] = []
        for rule in all_rules:
            definition = RuleDefinition.model_validate(rule.definition)
            listens = rule.id in listening
            if listens and rule.trigger is RuleTrigger.NO_REPLY:
                waited = body.no_reply_minutes or 0
                listens = waited >= (rule.no_reply_minutes or 0)
            evaluation = evaluate(definition, facts)
            matched = listens and evaluation.matched
            results.append(
                RuleTestRuleResult(
                    rule_id=rule.id,
                    name=rule.name,
                    priority=rule.priority,
                    dry_run=rule.dry_run,
                    listens=listens,
                    matched=matched,
                    checks=[
                        ConditionCheckRead(type=item.type, matched=item.matched, note=item.note)
                        for item in evaluation.checks
                    ],
                )
            )
            if not matched:
                continue
            if rule.dry_run:
                dry_runs.append(rule.id)
            elif matched_rule is None:
                matched_rule = rule  # first match wins
        actions = (
            RuleDefinition.model_validate(matched_rule.definition).actions if matched_rule else []
        )
        return RuleTestResult(
            matched_rule_id=matched_rule.id if matched_rule else None,
            actions=actions,
            dry_run_rule_ids=dry_runs,
            rules=results,
            not_checked=NOT_CHECKED_BY_TEST,
        )

    # --- execution log -------------------------------------------------------------------------

    def _execution_reads(self, executions: Sequence[AutomationExecution]) -> list[ExecutionRead]:
        ids = [execution.id for execution in executions]
        logs: dict[UUID, list[ActionLogRead]] = {execution_id: [] for execution_id in ids}
        if ids:
            for log in self.session.scalars(
                select(AutomationActionLog)
                .where(
                    AutomationActionLog.organization_id == self.organization_id,
                    AutomationActionLog.execution_id.in_(ids),
                )
                .order_by(AutomationActionLog.execution_id, AutomationActionLog.position)
            ):
                logs[log.execution_id].append(ActionLogRead.model_validate(log))
        rule_ids = {execution.rule_id for execution in executions}
        names = (
            {
                row.id: row.name
                for row in self.session.execute(
                    select(AutomationRule.id, AutomationRule.name).where(
                        AutomationRule.organization_id == self.organization_id,
                        AutomationRule.id.in_(rule_ids),
                    )
                )
            }
            if rule_ids
            else {}
        )
        return [
            ExecutionRead(
                id=execution.id,
                rule_id=execution.rule_id,
                rule_name=names.get(execution.rule_id),
                rule_version=execution.rule_version,
                trigger=execution.trigger,
                conversation_id=execution.conversation_id,
                message_id=execution.message_id,
                status=execution.status,
                skip_reason=execution.skip_reason,
                dry_run=execution.dry_run,
                started_at=execution.started_at,
                finished_at=execution.finished_at,
                actions=logs[execution.id],
            )
            for execution in executions
        ]

    def list_executions(
        self,
        page: PageParams,
        *,
        rule_id: UUID | None = None,
        conversation_id: UUID | None = None,
        status: ExecutionStatus | None = None,
    ) -> Page[ExecutionRead]:
        """Newest first. The cursor is the last execution's id."""
        query = select(AutomationExecution).where(
            AutomationExecution.organization_id == self.organization_id
        )
        if rule_id is not None:
            query = query.where(AutomationExecution.rule_id == rule_id)
        if conversation_id is not None:
            query = query.where(AutomationExecution.conversation_id == conversation_id)
        if status is not None:
            query = query.where(AutomationExecution.status == status)
        if page.after is not None:
            anchor = self.session.execute(
                select(AutomationExecution.started_at, AutomationExecution.id).where(
                    AutomationExecution.organization_id == self.organization_id,
                    AutomationExecution.id == page.after,
                )
            ).one_or_none()
            if anchor is not None:
                query = query.where(
                    tuple_(AutomationExecution.started_at, AutomationExecution.id) < tuple_(*anchor)
                )
        rows = list(
            self.session.scalars(
                query.order_by(
                    AutomationExecution.started_at.desc(), AutomationExecution.id.desc()
                ).limit(page.limit + 1)
            )
        )
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        return Page(
            items=self._execution_reads(rows),
            next_cursor=rows[-1].id if has_more and rows else None,
        )

    def get_execution(self, execution_id: UUID) -> ExecutionRead:
        execution = self.session.scalars(
            select(AutomationExecution).where(
                AutomationExecution.organization_id == self.organization_id,
                AutomationExecution.id == execution_id,
            )
        ).one_or_none()
        if execution is None:
            raise ExecutionNotFoundError
        return self._execution_reads([execution])[0]
