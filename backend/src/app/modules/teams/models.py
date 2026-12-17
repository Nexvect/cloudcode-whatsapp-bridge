"""Teams group members for inbox routing and visibility (spec sections 11.5 and 19.5)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utcnow
from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class TeamStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"  # soft archive: history (assignments, audit) keeps pointing here


class TeamRole(StrEnum):
    MEMBER = "member"
    MANAGER = "manager"  # a Client Manager who manages this team


class Team(UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin, Base):
    __tablename__ = "teams"
    __table_args__ = (
        # Lets other tables reference (team, organization) together: see TeamMembership.
        UniqueConstraint("id", "organization_id"),
        # Names are unique among ACTIVE teams; an archived "Sales" does not block a new one.
        Index(
            "uq_teams_active_name",
            "organization_id",
            "name",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        # At most one default team (where unrouted conversations go) per organization.
        Index(
            "uq_teams_one_default",
            "organization_id",
            unique=True,
            postgresql_where=text("is_default AND status = 'active'"),
        ),
    )

    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(500))
    is_default: Mapped[bool] = mapped_column(default=False, server_default="false")
    status: Mapped[TeamStatus] = mapped_column(
        str_enum_column_type(TeamStatus, "team_status"), default=TeamStatus.ACTIVE
    )
    archived_at: Mapped[datetime | None]


class TeamMembership(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "team_memberships"
    __table_args__ = (
        UniqueConstraint("team_id", "user_id"),
        # Composite foreign keys = tenant checks INSIDE the database (spec section 23.1):
        # the team must belong to the same organization as this row...
        ForeignKeyConstraint(
            ["team_id", "organization_id"],
            ["teams.id", "teams.organization_id"],
            ondelete="RESTRICT",
        ),
        # ...and the person must be a member of that organization.
        ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["organization_memberships.organization_id", "organization_memberships.user_id"],
            ondelete="RESTRICT",
        ),
    )

    team_id: Mapped[UUID] = mapped_column(index=True)
    user_id: Mapped[UUID] = mapped_column(index=True)
    role: Mapped[TeamRole] = mapped_column(
        str_enum_column_type(TeamRole, "team_role"), default=TeamRole.MEMBER
    )
    added_by_user_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
