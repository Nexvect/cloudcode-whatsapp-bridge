"""Authorization: the permission matrix per role, and tenant isolation (spec sections 19, 23.1).

The most important property of this product: a customer can never see or change another
customer's data, whatever URL they type.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.tenancy import set_tenant_context
from app.modules.identity.models import (
    MembershipStatus,
    OrganizationMembership,
    OrganizationRole,
    PlatformRole,
)
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration

INVITE = {"email": "someone@example.test", "full_name": "Someone", "role": "agent"}


class TestCrossTenantIsolation:
    """Admin of org A probing org B: every answer must be 404, never 403 or data."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", ""),
            ("patch", ""),
            ("get", "/users"),
            ("post", "/users"),
            ("get", "/teams"),
            ("post", "/teams"),
            ("get", "/audit-events"),
        ],
    )
    def test_other_organizations_are_invisible(
        self, client: TestClient, factory: Factory, method: str, path: str
    ) -> None:
        _, headers_a = factory.org_with_admin()
        org_b = factory.organization()
        body = {"name": "x"} if method in {"post", "patch"} else None
        if path == "/users" and method == "post":
            body = INVITE

        response = client.request(method, org_url(org_b.id, path), json=body, headers=headers_a)

        assert response.status_code == 404, response.text

    def test_row_level_security_hides_other_tenants_even_without_a_filter(
        self, factory: Factory, db_session: Session
    ) -> None:
        org_a, org_b = factory.organization(), factory.organization()
        factory.member(org_a, OrganizationRole.ADMIN)
        factory.member(org_b, OrganizationRole.ADMIN)

        set_tenant_context(db_session, org_a.id)
        # A "buggy" query with no organization filter at all:
        rows = db_session.scalars(select(OrganizationMembership)).all()

        assert {row.organization_id for row in rows} == {org_a.id}


class TestRolePermissions:
    def test_agent_and_manager_cannot_invite_but_admin_can(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization = factory.organization()
        for role in (OrganizationRole.AGENT, OrganizationRole.MANAGER):
            headers = factory.login(factory.member(organization, role))
            response = client.post(org_url(organization.id, "/users"), json=INVITE, headers=headers)
            assert response.status_code == 403, role
            assert response.json()["error"]["code"] == "PERMISSION_DENIED"

        admin = factory.login(factory.member(organization, OrganizationRole.ADMIN))
        assert (
            client.post(org_url(organization.id, "/users"), json=INVITE, headers=admin).status_code
            == 201
        )

    def test_manager_can_read_members_agent_cannot(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization = factory.organization()
        manager = factory.login(factory.member(organization, OrganizationRole.MANAGER))
        agent = factory.login(factory.member(organization, OrganizationRole.AGENT))
        assert client.get(org_url(organization.id, "/users"), headers=manager).status_code == 200
        assert client.get(org_url(organization.id, "/users"), headers=agent).status_code == 403

    def test_only_admin_changes_organization_settings(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization = factory.organization()
        manager = factory.login(factory.member(organization, OrganizationRole.MANAGER))
        admin = factory.login(factory.member(organization, OrganizationRole.ADMIN))
        change = {"timezone": "Asia/Karachi"}
        assert (
            client.patch(org_url(organization.id), json=change, headers=manager).status_code == 403
        )
        response = client.patch(org_url(organization.id), json=change, headers=admin)
        assert response.status_code == 200
        assert response.json()["timezone"] == "Asia/Karachi"

    def test_mass_assignment_is_rejected(self, client: TestClient, factory: Factory) -> None:
        organization, admin = factory.org_with_admin()
        response = client.patch(
            org_url(organization.id), json={"status": "suspended"}, headers=admin
        )
        assert response.status_code == 422  # status is not a writable field for clients


class TestMembershipLifecycle:
    def test_deactivated_member_loses_access_immediately(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization, admin = factory.org_with_admin()
        agent = factory.member(organization, OrganizationRole.AGENT)
        agent_headers = factory.login(agent)
        assert client.get(org_url(organization.id), headers=agent_headers).status_code == 200

        removed = client.delete(org_url(organization.id, f"/users/{agent.id}"), headers=admin)

        assert removed.status_code == 204
        # Same (still valid) access token, next request: the organization is gone for them.
        assert client.get(org_url(organization.id), headers=agent_headers).status_code == 404
        me = client.get("/api/v1/me", headers=agent_headers).json()
        assert me["memberships"] == []

    def test_last_admin_cannot_be_removed_or_demoted(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization = factory.organization()
        admin = factory.member(organization, OrganizationRole.ADMIN)
        headers = factory.login(admin)

        demote = client.patch(
            org_url(organization.id, f"/users/{admin.id}"), json={"role": "agent"}, headers=headers
        )
        remove = client.delete(org_url(organization.id, f"/users/{admin.id}"), headers=headers)

        assert demote.status_code == remove.status_code == 409
        assert demote.json()["error"]["code"] == "LAST_ADMIN"

    def test_second_admin_makes_demotion_possible(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization = factory.organization()
        admin = factory.member(organization, OrganizationRole.ADMIN)
        factory.member(organization, OrganizationRole.ADMIN)
        response = client.patch(
            org_url(organization.id, f"/users/{admin.id}"),
            json={"role": "client_manager"},
            headers=factory.login(admin),
        )
        assert response.status_code == 200
        assert response.json()["role"] == "client_manager"

    def test_inviting_an_active_member_again_is_a_conflict(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization, admin = factory.org_with_admin()
        existing = factory.member(organization, OrganizationRole.AGENT)
        response = client.post(
            org_url(organization.id, "/users"),
            json={**INVITE, "email": existing.email},
            headers=admin,
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "MEMBER_ALREADY_EXISTS"

    def test_pending_member_list_shows_invited_status(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization, admin = factory.org_with_admin()
        factory.member(organization, OrganizationRole.AGENT, status=MembershipStatus.INVITED)
        items = client.get(org_url(organization.id, "/users"), headers=admin).json()["items"]
        assert sorted(item["status"] for item in items) == ["active", "invited"]


class TestPlatformRoles:
    def test_super_admin_onboards_a_customer(self, client: TestClient, factory: Factory) -> None:
        headers = factory.login(factory.user(platform_role=PlatformRole.SUPER_ADMIN))
        created = client.post(
            "/api/v1/organizations",
            json={"name": "Ali Shoes", "slug": "ali-shoes"},
            headers=headers,
        )
        assert created.status_code == 201
        org_id = created.json()["id"]

        invite = client.post(
            f"/api/v1/organizations/{org_id}/users",
            json={"email": "owner@ali.test", "full_name": "Owner", "role": "client_admin"},
            headers=headers,
        )
        assert invite.status_code == 201

    def test_platform_role_does_not_grant_customer_content(
        self, client: TestClient, factory: Factory
    ) -> None:
        """Spec 19.2: platform staff do not inherit client permissions (e.g. the audit trail
        and team management stay closed without approved, audited support access)."""
        organization = factory.organization()
        headers = factory.login(factory.user(platform_role=PlatformRole.SUPER_ADMIN))
        assert (
            client.get(org_url(organization.id, "/audit-events"), headers=headers).status_code
            == 404
        )
        assert client.get(org_url(organization.id, "/teams"), headers=headers).status_code == 404
