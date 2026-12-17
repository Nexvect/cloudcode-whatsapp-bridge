"""Team endpoints (spec section 21.2)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.infrastructure.web.dependencies import DbSession
from app.modules.identity import OrgAccess, Permission, require_org_access
from app.modules.teams.schemas import (
    TeamCreate,
    TeamMemberAdd,
    TeamMemberRead,
    TeamRead,
    TeamUpdate,
)
from app.modules.teams.service import TeamService

router = APIRouter(prefix="/organizations/{organization_id}/teams", tags=["teams"])

TeamsRead = Annotated[OrgAccess, Depends(require_org_access(Permission.TEAMS_READ))]
TeamsManage = Annotated[OrgAccess, Depends(require_org_access(Permission.TEAMS_MANAGE))]
TeamMembersManage = Annotated[
    OrgAccess, Depends(require_org_access(Permission.TEAM_MEMBERS_MANAGE))
]


def get_service(session: DbSession) -> TeamService:
    return TeamService(session)


Service = Annotated[TeamService, Depends(get_service)]


@router.get("", summary="List teams")
def list_teams(
    access: TeamsRead, service: Service, include_archived: bool = False
) -> list[TeamRead]:
    return service.list_teams(access, include_archived=include_archived)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a team")
def create_team(body: TeamCreate, access: TeamsManage, service: Service) -> TeamRead:
    return service.create_team(access, body)


@router.patch("/{team_id}", summary="Rename a team or change the default team")
def update_team(team_id: UUID, body: TeamUpdate, access: TeamsManage, service: Service) -> TeamRead:
    return service.update_team(access, team_id, body)


@router.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Archive a team")
def archive_team(team_id: UUID, access: TeamsManage, service: Service) -> None:
    service.archive_team(access, team_id)


@router.get("/{team_id}/members", summary="List team members")
def list_team_members(team_id: UUID, access: TeamsRead, service: Service) -> list[TeamMemberRead]:
    return service.list_members(access, team_id)


@router.post("/{team_id}/members", status_code=status.HTTP_201_CREATED, summary="Add a team member")
def add_team_member(
    team_id: UUID, body: TeamMemberAdd, access: TeamMembersManage, service: Service
) -> TeamMemberRead:
    return service.add_member(access, team_id, body)


@router.delete(
    "/{team_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a team member",
)
def remove_team_member(
    team_id: UUID, user_id: UUID, access: TeamMembersManage, service: Service
) -> None:
    service.remove_member(access, team_id, user_id)
