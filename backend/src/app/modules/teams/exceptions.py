from __future__ import annotations

from app.core.errors import ConflictError, NotFoundError, ValidationFailedError


class TeamNotFoundError(NotFoundError):
    code = "TEAM_NOT_FOUND"
    default_message = "Team not found."


class TeamNameTakenError(ConflictError):
    code = "TEAM_NAME_TAKEN"
    default_message = "An active team with this name already exists."


class DefaultTeamArchiveError(ConflictError):
    code = "DEFAULT_TEAM_CANNOT_BE_ARCHIVED"
    default_message = "Choose another default team before archiving this one."


class TeamArchivedError(ConflictError):
    code = "TEAM_ARCHIVED"
    default_message = "This team is archived."


class TeamMemberAlreadyExistsError(ConflictError):
    code = "TEAM_MEMBER_ALREADY_EXISTS"
    default_message = "This person is already in the team."


class TeamMemberNotFoundError(NotFoundError):
    code = "TEAM_MEMBER_NOT_FOUND"
    default_message = "This person is not in the team."


class NotAnOrganizationMemberError(ValidationFailedError):
    code = "NOT_AN_ORGANIZATION_MEMBER"
    default_message = "Only members of this organization can join its teams."
