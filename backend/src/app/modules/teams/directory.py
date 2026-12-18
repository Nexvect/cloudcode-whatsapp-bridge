"""Read-only team lookups for other modules (the inbox routes and scopes conversations by team).

Other modules ask through these functions instead of querying team tables. All need the tenant
bound (RLS) and always filter by organization as well.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.teams.models import Team, TeamMembership, TeamRole, TeamStatus


@dataclass(frozen=True, slots=True)
class UserTeams:
    """The teams one person belongs to, and the subset they manage."""

    member_of: frozenset[UUID]
    manages: frozenset[UUID]


def default_team_id(session: Session, organization_id: UUID) -> UUID | None:
    """Where new conversations go: the organization's active default team, if it has one."""
    return session.scalar(
        select(Team.id).where(
            Team.organization_id == organization_id,
            Team.is_default.is_(True),
            Team.status == TeamStatus.ACTIVE,
        )
    )


def teams_of_user(session: Session, organization_id: UUID, user_id: UUID) -> UserTeams:
    """Active teams only: an archived team's queue is nobody's queue any more."""
    rows = session.execute(
        select(TeamMembership.team_id, TeamMembership.role)
        .join(
            Team,
            (Team.id == TeamMembership.team_id)
            & (Team.organization_id == TeamMembership.organization_id),
        )
        .where(
            TeamMembership.organization_id == organization_id,
            TeamMembership.user_id == user_id,
            Team.status == TeamStatus.ACTIVE,
        )
    ).all()
    return UserTeams(
        member_of=frozenset(row[0] for row in rows),
        manages=frozenset(row[0] for row in rows if row[1] is TeamRole.MANAGER),
    )


def is_active_team(session: Session, organization_id: UUID, team_id: UUID) -> bool:
    return (
        session.scalar(
            select(Team.id).where(
                Team.organization_id == organization_id,
                Team.id == team_id,
                Team.status == TeamStatus.ACTIVE,
            )
        )
        is not None
    )


def is_team_member(session: Session, organization_id: UUID, team_id: UUID, user_id: UUID) -> bool:
    return (
        session.scalar(
            select(TeamMembership.id).where(
                TeamMembership.organization_id == organization_id,
                TeamMembership.team_id == team_id,
                TeamMembership.user_id == user_id,
            )
        )
        is not None
    )


def team_names(
    session: Session, organization_id: UUID, team_ids: Iterable[UUID]
) -> dict[UUID, str]:
    ids = set(team_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(Team.id, Team.name).where(Team.organization_id == organization_id, Team.id.in_(ids))
    ).all()
    return {row[0]: row[1] for row in rows}


def active_team_ids(session: Session, organization_id: UUID, ids: Iterable[UUID]) -> set[UUID]:
    """Which of these teams exist in the organization and are not archived (automation checks
    the teams a rule assigns to)."""
    wanted = set(ids)
    if not wanted:
        return set()
    return set(
        session.scalars(
            select(Team.id).where(
                Team.organization_id == organization_id,
                Team.id.in_(wanted),
                Team.status == TeamStatus.ACTIVE,
            )
        )
    )


def team_member_ids(session: Session, organization_id: UUID, team_ids: Iterable[UUID]) -> set[UUID]:
    """Everyone in these active teams (members and managers). Needs the tenant bound (RLS)."""
    wanted = list(set(team_ids))
    if not wanted:
        return set()
    rows = session.scalars(
        select(TeamMembership.user_id)
        .join(
            Team,
            (Team.id == TeamMembership.team_id)
            & (Team.organization_id == TeamMembership.organization_id),
        )
        .where(
            TeamMembership.organization_id == organization_id,
            TeamMembership.team_id.in_(wanted),
            Team.status == TeamStatus.ACTIVE,
        )
    )
    return set(rows)
