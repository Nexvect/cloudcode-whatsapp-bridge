from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.modules.teams.models import TeamRole, TeamStatus

TeamName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class TeamCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: TeamName
    description: Description | None = None
    is_default: bool = False


class TeamUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: TeamName | None = None
    description: Description | None = None
    is_default: bool | None = None


class TeamRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    is_default: bool
    status: TeamStatus
    created_at: datetime
    updated_at: datetime


class TeamMemberAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    role: TeamRole = TeamRole.MEMBER


class TeamMemberRead(BaseModel):
    user_id: UUID
    email: str
    full_name: str
    role: TeamRole
    added_at: datetime
