"""Organization = one client company (tenant) using the application."""

from __future__ import annotations

from enum import StrEnum

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum_column_type


class OrganizationStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class Organization(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    status: Mapped[OrganizationStatus] = mapped_column(
        str_enum_column_type(OrganizationStatus, "organization_status"),
        default=OrganizationStatus.ACTIVE,
    )
    # IANA time zone name (e.g. "Asia/Karachi"): used to display times and schedule bulk runs.
    # Timestamps themselves are always stored in UTC.
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
