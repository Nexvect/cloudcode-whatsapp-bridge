"""Teams module: groups of organization members used for routing and visibility."""

from app.modules.teams.directory import (
    UserTeams,
    active_team_ids,
    default_team_id,
    is_active_team,
    is_team_member,
    team_member_ids,
    team_names,
    teams_of_user,
)
from app.modules.teams.models import TeamRole, TeamStatus
from app.modules.teams.schemas import TeamRead
from app.modules.teams.service import TeamService

__all__ = [
    "TeamRead",
    "TeamRole",
    "TeamService",
    "TeamStatus",
    "UserTeams",
    "active_team_ids",
    "default_team_id",
    "is_active_team",
    "is_team_member",
    "team_member_ids",
    "team_names",
    "teams_of_user",
]
