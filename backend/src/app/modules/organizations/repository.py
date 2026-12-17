"""Database access for organizations. Queries only: no business rules, no commits.

``organizations`` is the tenant table itself, so it is not tenant-scoped. Tenant-owned tables
(contacts, conversations, ...) use ``TenantScopedRepository`` instead.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.organizations.models import Organization


class OrganizationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, organization_id: UUID) -> Organization | None:
        return self.session.get(Organization, organization_id)

    def get_many(self, organization_ids: Sequence[UUID]) -> Sequence[Organization]:
        if not organization_ids:
            return []
        return self.session.scalars(
            select(Organization).where(Organization.id.in_(organization_ids))
        ).all()

    def slug_exists(self, slug: str) -> bool:
        return (
            self.session.scalar(select(Organization.id).where(Organization.slug == slug))
            is not None
        )

    def list(self, *, limit: int, after: UUID | None = None) -> Sequence[Organization]:
        query = select(Organization).order_by(Organization.id).limit(limit)
        if after is not None:
            query = query.where(Organization.id > after)
        return self.session.scalars(query).all()

    def add(self, organization: Organization) -> Organization:
        self.session.add(organization)
        self.session.flush()  # sends the INSERT now so constraint errors surface here
        return organization
