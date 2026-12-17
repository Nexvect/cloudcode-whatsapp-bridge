"""Automation endpoints: rules, priority order, the dry-run test panel and the run log.

Reading needs ``automation.read`` (every role); changing rules needs ``automation.manage``
(admins and managers). The test panel changes nothing, so readers may use it too.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.infrastructure.web.dependencies import DbSession
from app.modules.automation.models import ExecutionStatus, RuleTrigger
from app.modules.automation.schemas import (
    ExecutionRead,
    RuleCreate,
    RuleRead,
    RuleReorder,
    RuleTestRequest,
    RuleTestResult,
    RuleUpdate,
)
from app.modules.automation.service import AutomationService
from app.modules.identity import OrgAccess, Permission, require_org_access

router = APIRouter(prefix="/organizations/{organization_id}/automation", tags=["automation"])

AutomationRead = Annotated[OrgAccess, Depends(require_org_access(Permission.AUTOMATION_READ))]
AutomationManage = Annotated[OrgAccess, Depends(require_org_access(Permission.AUTOMATION_MANAGE))]


def _page(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50, after: UUID | None = None
) -> PageParams:
    return PageParams(limit=limit, after=after)


Paging = Annotated[PageParams, Depends(_page)]


@router.get("/rules", summary="List automation rules in priority order")
def list_rules(
    access: AutomationRead, session: DbSession, trigger: RuleTrigger | None = None
) -> list[RuleRead]:
    return AutomationService(session, access.organization_id).list_rules(trigger=trigger)


@router.post("/rules", status_code=status.HTTP_201_CREATED, summary="Create a rule")
def create_rule(body: RuleCreate, access: AutomationManage, session: DbSession) -> RuleRead:
    return AutomationService(session, access.organization_id).create_rule(
        body, actor=access.audit_actor
    )


@router.get("/rules/{rule_id}", summary="Get a rule")
def get_rule(rule_id: UUID, access: AutomationRead, session: DbSession) -> RuleRead:
    return AutomationService(session, access.organization_id).get_rule(rule_id)


@router.patch("/rules/{rule_id}", summary="Change a rule (send the version you last read)")
def update_rule(
    rule_id: UUID, body: RuleUpdate, access: AutomationManage, session: DbSession
) -> RuleRead:
    return AutomationService(session, access.organization_id).update_rule(
        rule_id, body, actor=access.audit_actor
    )


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a rule")
def delete_rule(rule_id: UUID, access: AutomationManage, session: DbSession) -> None:
    AutomationService(session, access.organization_id).archive_rule(
        rule_id, actor=access.audit_actor
    )


@router.put("/rules/order", summary="Set the order rules run in (first match wins)")
def reorder_rules(
    body: RuleReorder, access: AutomationManage, session: DbSession
) -> list[RuleRead]:
    return AutomationService(session, access.organization_id).reorder(
        body, actor=access.audit_actor
    )


@router.post("/test", summary="Try the rules on a made-up message (changes nothing)")
def test_rules(body: RuleTestRequest, access: AutomationRead, session: DbSession) -> RuleTestResult:
    return AutomationService(session, access.organization_id).test(body)


@router.get("/executions", summary="What the rules did, newest first")
def list_executions(
    access: AutomationRead,
    session: DbSession,
    paging: Paging,
    rule_id: UUID | None = None,
    conversation_id: UUID | None = None,
    status: ExecutionStatus | None = None,
) -> Page[ExecutionRead]:
    return AutomationService(session, access.organization_id).list_executions(
        paging, rule_id=rule_id, conversation_id=conversation_id, status=status
    )


@router.get("/executions/{execution_id}", summary="One rule run with its actions")
def get_execution(execution_id: UUID, access: AutomationRead, session: DbSession) -> ExecutionRead:
    return AutomationService(session, access.organization_id).get_execution(execution_id)
