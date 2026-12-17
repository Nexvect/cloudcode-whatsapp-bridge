from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select, update

from app.db.tenancy import TenantScopedRepository
from app.modules.teams.models import Team, TeamMembership, TeamRole, TeamStatus


class TeamRepository(TenantScopedRepository[Team]):
    model = Team

    def list_teams(self, *, include_archived: bool) -> Sequence[Team]:
        query = self._select().order_by(Team.name)
        if not include_archived:
            query = query.where(Team.status == TeamStatus.ACTIVE)
        return self.session.scalars(query).all()

    def active_name_exists(self, name: str, *, excluding: UUID | None = None) -> bool:
        query = self._select().where(Team.status == TeamStatus.ACTIVE, Team.name == name)
        if excluding is not None:
            query = query.where(Team.id != excluding)
        return self.session.scalars(query.limit(1)).first() is not None

    def clear_default(self) -> None:
        self.session.execute(
            update(Team)
            .where(Team.organization_id == self.organization_id, Team.is_default.is_(True))
            .values(is_default=False)
        )


class TeamMembershipRepository(TenantScopedRepository[TeamMembership]):
    model = TeamMembership

    def list_for_team(self, team_id: UUID) -> Sequence[TeamMembership]:
        return self.session.scalars(
            self._select().where(TeamMembership.team_id == team_id).order_by(TeamMembership.id)
        ).all()

    def get_member(self, team_id: UUID, user_id: UUID) -> TeamMembership | None:
        return self.session.scalars(
            self._select().where(
                TeamMembership.team_id == team_id, TeamMembership.user_id == user_id
            )
        ).one_or_none()

    def is_manager(self, team_id: UUID, user_id: UUID) -> bool:
        member = self.get_member(team_id, user_id)
        return member is not None and member.role is TeamRole.MANAGER

    def team_ids_for_user(self, user_id: UUID) -> list[UUID]:
        return list(
            self.session.scalars(
                select(TeamMembership.team_id).where(
                    TeamMembership.organization_id == self.organization_id,
                    TeamMembership.user_id == user_id,
                )
            )
        )

    def remove(self, membership: TeamMembership) -> None:
        self.session.delete(membership)
        self.session.flush()
