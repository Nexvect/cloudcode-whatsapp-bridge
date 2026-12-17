"""Team management.

Scoped permission example: a Client Admin (``teams.manage``) may change any team. A Client
Manager only has ``teams.members.manage``, which this service narrows to "teams where you are
the team's manager", and they may only add plain members, never promote someone to manager.
The route lets both in; THIS file applies the scope. Scope checks must live in the service,
where the data is, not in the UI.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import PermissionDeniedError
from app.core.time import utcnow
from app.infrastructure.audit import record_audit
from app.modules.identity import OrgAccess, Permission, is_organization_member, user_summaries
from app.modules.teams.exceptions import (
    DefaultTeamArchiveError,
    NotAnOrganizationMemberError,
    TeamArchivedError,
    TeamMemberAlreadyExistsError,
    TeamMemberNotFoundError,
    TeamNameTakenError,
    TeamNotFoundError,
)
from app.modules.teams.models import Team, TeamMembership, TeamRole, TeamStatus
from app.modules.teams.repository import TeamMembershipRepository, TeamRepository
from app.modules.teams.schemas import (
    TeamCreate,
    TeamMemberAdd,
    TeamMemberRead,
    TeamRead,
    TeamUpdate,
)


class TeamService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _teams(self, access: OrgAccess) -> TeamRepository:
        return TeamRepository(self.session, access.organization_id)

    def _members(self, access: OrgAccess) -> TeamMembershipRepository:
        return TeamMembershipRepository(self.session, access.organization_id)

    def _get(self, access: OrgAccess, team_id: UUID) -> Team:
        team = self._teams(access).get(team_id)
        if team is None:
            raise TeamNotFoundError
        return team

    # --- teams --------------------------------------------------------------------------------

    def list_teams(self, access: OrgAccess, *, include_archived: bool = False) -> list[TeamRead]:
        teams = self._teams(access).list_teams(include_archived=include_archived)
        return [TeamRead.model_validate(team) for team in teams]

    def create_team(self, access: OrgAccess, data: TeamCreate) -> TeamRead:
        teams = self._teams(access)
        if teams.active_name_exists(data.name):
            raise TeamNameTakenError
        if data.is_default:
            teams.clear_default()
        try:
            team = teams.add(
                Team(
                    organization_id=access.organization_id,
                    name=data.name,
                    description=data.description,
                    is_default=data.is_default,
                )
            )
        except IntegrityError as exc:  # a concurrent request created the same name
            self.session.rollback()
            raise TeamNameTakenError from exc
        record_audit(
            self.session,
            actor=access.audit_actor,
            action="team.created",
            organization_id=access.organization_id,
            entity_type="team",
            entity_id=team.id,
            summary={"name": team.name, "is_default": team.is_default},
        )
        return self._commit_and_read(team)

    def update_team(self, access: OrgAccess, team_id: UUID, data: TeamUpdate) -> TeamRead:
        team = self._get(access, team_id)
        if team.status is TeamStatus.ARCHIVED:
            raise TeamArchivedError
        teams = self._teams(access)
        changes = data.model_dump(exclude_unset=True)
        if "name" in changes and teams.active_name_exists(changes["name"], excluding=team.id):
            raise TeamNameTakenError
        if changes.get("is_default") is True and not team.is_default:
            teams.clear_default()
        before = {field: getattr(team, field) for field in changes}
        for field, value in changes.items():
            setattr(team, field, value)
        record_audit(
            self.session,
            actor=access.audit_actor,
            action="team.updated",
            organization_id=access.organization_id,
            entity_type="team",
            entity_id=team.id,
            summary={"before": before, "after": changes},
        )
        return self._commit_and_read(team)

    def archive_team(self, access: OrgAccess, team_id: UUID) -> None:
        team = self._get(access, team_id)
        if team.status is TeamStatus.ARCHIVED:
            return
        if team.is_default:
            raise DefaultTeamArchiveError
        team.status = TeamStatus.ARCHIVED
        team.archived_at = utcnow()
        record_audit(
            self.session,
            actor=access.audit_actor,
            action="team.archived",
            organization_id=access.organization_id,
            entity_type="team",
            entity_id=team.id,
        )
        self.session.commit()

    def _commit_and_read(self, team: Team) -> TeamRead:
        self.session.flush()
        self.session.refresh(team)
        result = TeamRead.model_validate(team)
        self.session.commit()
        return result

    # --- members ------------------------------------------------------------------------------

    def list_members(self, access: OrgAccess, team_id: UUID) -> list[TeamMemberRead]:
        self._get(access, team_id)
        memberships = self._members(access).list_for_team(team_id)
        people = user_summaries(self.session, (m.user_id for m in memberships))
        return [
            TeamMemberRead(
                user_id=m.user_id,
                email=people[m.user_id].email,
                full_name=people[m.user_id].full_name,
                role=m.role,
                added_at=m.created_at,
            )
            for m in memberships
            if m.user_id in people
        ]

    def _require_member_scope(self, access: OrgAccess, team_id: UUID, role: TeamRole) -> None:
        if access.has(Permission.TEAMS_MANAGE):
            return  # admins: any team, any role
        is_team_manager = self._members(access).is_manager(team_id, access.principal.user_id)
        if not is_team_manager or role is not TeamRole.MEMBER:
            raise PermissionDeniedError

    def add_member(self, access: OrgAccess, team_id: UUID, data: TeamMemberAdd) -> TeamMemberRead:
        team = self._get(access, team_id)
        if team.status is TeamStatus.ARCHIVED:
            raise TeamArchivedError
        self._require_member_scope(access, team_id, data.role)
        if not is_organization_member(self.session, access.organization_id, data.user_id):
            raise NotAnOrganizationMemberError
        members = self._members(access)
        if members.get_member(team_id, data.user_id) is not None:
            raise TeamMemberAlreadyExistsError
        membership = members.add(
            TeamMembership(
                organization_id=access.organization_id,
                team_id=team_id,
                user_id=data.user_id,
                role=data.role,
                added_by_user_id=access.principal.user_id,
            )
        )
        record_audit(
            self.session,
            actor=access.audit_actor,
            action="team.member_added",
            organization_id=access.organization_id,
            entity_type="team",
            entity_id=team_id,
            summary={"user_id": str(data.user_id), "role": data.role.value},
        )
        person = user_summaries(self.session, [data.user_id])[data.user_id]
        self.session.refresh(membership)
        result = TeamMemberRead(
            user_id=person.id,
            email=person.email,
            full_name=person.full_name,
            role=membership.role,
            added_at=membership.created_at,
        )
        self.session.commit()
        return result

    def remove_member(self, access: OrgAccess, team_id: UUID, user_id: UUID) -> None:
        self._get(access, team_id)
        members = self._members(access)
        membership = members.get_member(team_id, user_id)
        if membership is None:
            raise TeamMemberNotFoundError
        self._require_member_scope(access, team_id, membership.role)
        # Visibility ends immediately; who-was-assigned history stays in audit/conversations.
        members.remove(membership)
        record_audit(
            self.session,
            actor=access.audit_actor,
            action="team.member_removed",
            organization_id=access.organization_id,
            entity_type="team",
            entity_id=team_id,
            summary={"user_id": str(user_id), "role": membership.role.value},
        )
        self.session.commit()

    def team_ids_for_user(self, access: OrgAccess, user_id: UUID) -> list[UUID]:
        """Used later by the inbox to decide which conversations an agent can see."""
        return self._members(access).team_ids_for_user(user_id)
