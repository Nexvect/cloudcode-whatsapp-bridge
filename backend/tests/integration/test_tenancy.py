"""Tenant isolation: both locks (repository filter and Postgres Row-Level Security).

Uses a throw-away ``test_widgets`` table created inside the test transaction (Postgres DDL is
transactional, so it disappears on rollback).
"""

from __future__ import annotations

from collections.abc import Iterator
from uuid import UUID

import pytest
from sqlalchemy import String, func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.errors import TenantMismatchError
from app.db.base import Base, TenantMixin, UUIDPrimaryKeyMixin
from app.db.tenancy import (
    TenantScopedRepository,
    enable_tenant_rls_sql,
    set_platform_context,
    set_tenant_context,
)
from app.modules.organizations.models import Organization

pytestmark = pytest.mark.integration


class Widget(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "test_widgets"
    name: Mapped[str] = mapped_column(String(50))


class WidgetRepository(TenantScopedRepository[Widget]):
    model = Widget


@pytest.fixture
def two_tenants(db_session: Session) -> Iterator[tuple[UUID, UUID]]:
    Base.metadata.tables[Widget.__tablename__].create(bind=db_session.connection())
    org_a = Organization(name="A", slug="tenant-a")
    org_b = Organization(name="B", slug="tenant-b")
    db_session.add_all([org_a, org_b])
    db_session.flush()
    db_session.add_all(
        [
            Widget(organization_id=org_a.id, name="a-1"),
            Widget(organization_id=org_a.id, name="a-2"),
            Widget(organization_id=org_b.id, name="b-1"),
        ]
    )
    db_session.flush()
    yield org_a.id, org_b.id


class TestRepositoryFilter:
    def test_only_returns_own_tenant_rows(
        self, db_session: Session, two_tenants: tuple[UUID, UUID]
    ) -> None:
        org_a, _ = two_tenants
        names = [widget.name for widget in WidgetRepository(db_session, org_a).list(limit=10)]
        assert sorted(names) == ["a-1", "a-2"]

    def test_cannot_read_another_tenants_row_by_id(
        self, db_session: Session, two_tenants: tuple[UUID, UUID]
    ) -> None:
        org_a, org_b = two_tenants
        b_widget = WidgetRepository(db_session, org_b).list(limit=1)[0]
        assert WidgetRepository(db_session, org_a).get(b_widget.id) is None  # IDOR blocked

    def test_refuses_to_write_into_another_tenant(
        self, db_session: Session, two_tenants: tuple[UUID, UUID]
    ) -> None:
        org_a, org_b = two_tenants
        with pytest.raises(TenantMismatchError):
            WidgetRepository(db_session, org_a).add(Widget(organization_id=org_b, name="x"))


class TestRowLevelSecurity:
    @pytest.fixture(autouse=True)
    def _enable_rls(self, db_session: Session, two_tenants: tuple[UUID, UUID]) -> None:
        for statement in enable_tenant_rls_sql("test_widgets"):
            db_session.execute(text(statement))

    def _visible_count(self, session: Session) -> int:
        # Deliberately WITHOUT a tenant filter: simulates a buggy query.
        return session.scalar(select(func.count()).select_from(Widget)) or 0

    def test_buggy_unfiltered_query_sees_only_current_tenant(
        self, db_session: Session, two_tenants: tuple[UUID, UUID]
    ) -> None:
        org_a, org_b = two_tenants
        set_tenant_context(db_session, org_a)
        assert self._visible_count(db_session) == 2
        set_tenant_context(db_session, org_b)
        assert self._visible_count(db_session) == 1

    def test_no_tenant_context_means_no_rows(self, db_session: Session) -> None:
        assert self._visible_count(db_session) == 0

    def test_platform_context_sees_everything(self, db_session: Session) -> None:
        set_platform_context(db_session)
        assert self._visible_count(db_session) == 3

    def test_cannot_insert_into_another_tenant(
        self, db_session: Session, two_tenants: tuple[UUID, UUID]
    ) -> None:
        org_a, org_b = two_tenants
        set_tenant_context(db_session, org_a)
        with pytest.raises(ProgrammingError, match="row-level security"):
            db_session.execute(
                text(
                    "INSERT INTO test_widgets (id, organization_id, name) VALUES (:id, :org, 'x')"
                ),
                {"id": "00000000-0000-7000-8000-000000000001", "org": org_b},
            )
