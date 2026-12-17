"""Tenant isolation: the base repository (lock #1) and Postgres Row-Level Security (lock #2).

Lock #1, application filter: ``TenantScopedRepository`` adds ``organization_id = :current_org``
to every query automatically, so a developer cannot forget it.

Lock #2, database filter: Row-Level Security policies make Postgres itself hide other tenants'
rows, even if a query forgets the filter. The application sets the current tenant for each
transaction with ``set_tenant_context``. RLS is enabled per table in migrations with
``enable_tenant_rls_sql``.

Defence in depth: either lock alone should be enough; we keep both because bugs happen.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar, cast
from uuid import UUID

from sqlalchemy import Select, select, text
from sqlalchemy.orm import Session

from app.core.errors import TenantMismatchError
from app.db.base import TenantMixin

TENANT_SETTING = "app.current_organization_id"
BYPASS_SETTING = "app.bypass_rls"


# ---------------------------------------------------------------------------------------------
# Lock #2: Row-Level Security
# ---------------------------------------------------------------------------------------------


def set_tenant_context(session: Session, organization_id: UUID) -> None:
    """Tell Postgres which tenant this transaction acts for (``SET LOCAL``: transaction only)."""
    session.execute(
        text("SELECT set_config(:name, :value, true)"),
        {"name": TENANT_SETTING, "value": str(organization_id)},
    )


def set_platform_context(session: Session) -> None:
    """Allow a trusted system job (e.g. the outbox relay) to see all tenants in this transaction.

    Only call this from background jobs or audited platform-admin code paths, never from code
    that serves a client request.
    """
    session.execute(
        text("SELECT set_config(:name, 'on', true)"),
        {"name": BYPASS_SETTING},
    )


def enable_tenant_rls_sql(table_name: str) -> list[str]:
    """SQL statements a migration runs to protect a tenant-owned table with RLS.

    ``FORCE`` makes the policy apply to the table owner as well (otherwise the app's DB user,
    which usually owns the tables, would silently bypass it). Superusers always bypass RLS, so
    the application must never connect as a superuser.
    """
    current_tenant = f"NULLIF(current_setting('{TENANT_SETTING}', true), '')::uuid"
    bypass = f"current_setting('{BYPASS_SETTING}', true) = 'on'"
    condition = f"({bypass} OR organization_id = {current_tenant})"
    return [
        f'ALTER TABLE "{table_name}" ENABLE ROW LEVEL SECURITY',
        f'ALTER TABLE "{table_name}" FORCE ROW LEVEL SECURITY',
        (
            f'CREATE POLICY tenant_isolation ON "{table_name}" '
            f"USING {condition} WITH CHECK {condition}"
        ),
    ]


def disable_tenant_rls_sql(table_name: str) -> list[str]:
    """Reverse of ``enable_tenant_rls_sql``, for migration downgrades."""
    return [
        f'DROP POLICY IF EXISTS tenant_isolation ON "{table_name}"',
        f'ALTER TABLE "{table_name}" NO FORCE ROW LEVEL SECURITY',
        f'ALTER TABLE "{table_name}" DISABLE ROW LEVEL SECURITY',
    ]


# ---------------------------------------------------------------------------------------------
# Lock #1: tenant-scoped repository
# ---------------------------------------------------------------------------------------------


class TenantScopedRepository[ModelT: TenantMixin]:
    """Base class for repositories of tenant-owned tables.

    Subclasses set ``model``. Every read is filtered by the tenant this repository was created
    for, and every write is checked to belong to it.
    """

    model: ClassVar[type[Any]]

    def __init__(self, session: Session, organization_id: UUID) -> None:
        self.session = session
        self.organization_id = organization_id

    def _select(self) -> Select[ModelT]:
        """Start every query from here: the tenant filter is already applied."""
        return cast(
            "Select[ModelT]",
            select(self.model).where(self.model.organization_id == self.organization_id),
        )

    def get(self, entity_id: UUID) -> ModelT | None:
        return self.session.scalars(self._select().where(self.model.id == entity_id)).one_or_none()

    def list(self, *, limit: int, after: UUID | None = None) -> Sequence[ModelT]:
        query = self._select().order_by(self.model.id).limit(limit)
        if after is not None:
            query = query.where(self.model.id > after)
        return self.session.scalars(query).all()

    def add(self, entity: ModelT) -> ModelT:
        if entity.organization_id != self.organization_id:
            raise TenantMismatchError(
                "Refusing to write a record into a different organization.",
                details={"model": type(entity).__name__},
            )
        self.session.add(entity)
        self.session.flush()
        return entity


__all__ = [
    "BYPASS_SETTING",
    "TENANT_SETTING",
    "TenantScopedRepository",
    "disable_tenant_rls_sql",
    "enable_tenant_rls_sql",
    "set_platform_context",
    "set_tenant_context",
]
