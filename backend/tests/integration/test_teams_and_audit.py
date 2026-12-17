"""Teams (scoped manager permissions, database-level tenant checks) and the audit trail."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.tenancy import platform_scope, set_tenant_context
from app.infrastructure.audit import AuditEvent
from app.modules.identity.models import OrganizationRole
from app.modules.organizations.models import Organization
from app.modules.teams.models import Team, TeamMembership, TeamRole
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration


def create_team(
    client: TestClient, organization: Organization, headers: dict[str, str], **fields: object
) -> dict[str, object]:
    response = client.post(
        org_url(organization.id, "/teams"), json={"name": "Sales", **fields}, headers=headers
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


class TestTeams:
    def test_admin_creates_lists_and_renames(self, client: TestClient, factory: Factory) -> None:
        organization, admin = factory.org_with_admin()
        team = create_team(client, organization, admin)

        duplicate = client.post(
            org_url(organization.id, "/teams"), json={"name": "Sales"}, headers=admin
        )
        assert duplicate.status_code == 409
        renamed = client.patch(
            org_url(organization.id, f"/teams/{team['id']}"),
            json={"name": "Sales PK"},
            headers=admin,
        )
        assert renamed.json()["name"] == "Sales PK"
        names = [
            t["name"] for t in client.get(org_url(organization.id, "/teams"), headers=admin).json()
        ]
        assert names == ["Sales PK"]

    def test_only_one_default_team(self, client: TestClient, factory: Factory) -> None:
        organization, admin = factory.org_with_admin()
        first = create_team(client, organization, admin, name="General", is_default=True)
        create_team(client, organization, admin, name="Support", is_default=True)

        teams = client.get(org_url(organization.id, "/teams"), headers=admin).json()
        assert [t["name"] for t in teams if t["is_default"]] == ["Support"]
        # The old default can now be archived; the current default cannot.
        assert (
            client.delete(
                org_url(organization.id, f"/teams/{first['id']}"), headers=admin
            ).status_code
            == 204
        )
        default_id = next(t["id"] for t in teams if t["is_default"])
        blocked = client.delete(org_url(organization.id, f"/teams/{default_id}"), headers=admin)
        assert blocked.json()["error"]["code"] == "DEFAULT_TEAM_CANNOT_BE_ARCHIVED"

    def test_archived_name_can_be_reused(self, client: TestClient, factory: Factory) -> None:
        organization, admin = factory.org_with_admin()
        team = create_team(client, organization, admin)
        client.delete(org_url(organization.id, f"/teams/{team['id']}"), headers=admin)
        create_team(client, organization, admin)  # no conflict with the archived "Sales"

    def test_only_organization_members_can_join(self, client: TestClient, factory: Factory) -> None:
        organization, admin = factory.org_with_admin()
        outsider = factory.member(factory.organization(), OrganizationRole.AGENT)
        team = create_team(client, organization, admin)
        response = client.post(
            org_url(organization.id, f"/teams/{team['id']}/members"),
            json={"user_id": str(outsider.id)},
            headers=admin,
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "NOT_AN_ORGANIZATION_MEMBER"


class TestManagerScope:
    def test_manager_manages_only_their_own_team(
        self, client: TestClient, factory: Factory, db_session: Session
    ) -> None:
        organization, admin = factory.org_with_admin()
        manager = factory.member(organization, OrganizationRole.MANAGER)
        agent = factory.member(organization, OrganizationRole.AGENT)
        sales = create_team(client, organization, admin, name="Sales")
        support = create_team(client, organization, admin, name="Support")
        client.post(
            org_url(organization.id, f"/teams/{sales['id']}/members"),
            json={"user_id": str(manager.id), "role": "manager"},
            headers=admin,
        )
        manager_headers = factory.login(manager)

        own = client.post(
            org_url(organization.id, f"/teams/{sales['id']}/members"),
            json={"user_id": str(agent.id)},
            headers=manager_headers,
        )
        other = client.post(
            org_url(organization.id, f"/teams/{support['id']}/members"),
            json={"user_id": str(agent.id)},
            headers=manager_headers,
        )
        promote = client.post(
            org_url(organization.id, f"/teams/{sales['id']}/members"),
            json={"user_id": str(admin_user_id(db_session, organization)), "role": "manager"},
            headers=manager_headers,
        )
        create = client.post(
            org_url(organization.id, "/teams"), json={"name": "Mine"}, headers=manager_headers
        )

        assert own.status_code == 201
        assert other.status_code == 403  # not their team
        assert promote.status_code == 403  # managers cannot create managers
        assert create.status_code == 403  # creating teams is admin-only


def admin_user_id(session: Session, organization: Organization) -> object:
    set_tenant_context(session, organization.id)
    return session.execute(
        text(
            "SELECT user_id FROM organization_memberships "
            "WHERE organization_id = :org AND role = 'client_admin' LIMIT 1"
        ),
        {"org": organization.id},
    ).scalar_one()


class TestDatabaseGuards:
    def test_team_membership_cannot_point_to_another_tenants_team(
        self, factory: Factory, db_session: Session
    ) -> None:
        """Composite foreign key (team_id, organization_id): even buggy code that skips every
        application check cannot attach a member to another organization's team."""
        org_a, org_b = factory.organization(), factory.organization()
        user_a = factory.member(org_a, OrganizationRole.AGENT)
        with platform_scope(db_session):
            team_b = Team(organization_id=org_b.id, name="B team")
            db_session.add(team_b)
            db_session.flush()
        # Buggy code acting for tenant A (so RLS lets the row through) tries to attach an
        # A member to B's team. Only the composite foreign key stands in the way.
        set_tenant_context(db_session, org_a.id)
        # pytest.raises sits OUTSIDE platform_scope: a failed transaction is abandoned, and
        # the scope must not try to run SQL in it afterwards.
        with pytest.raises(IntegrityError, match="fk_team_memberships_team_id_teams"):
            db_session.add(
                TeamMembership(
                    organization_id=org_a.id,
                    team_id=team_b.id,
                    user_id=user_a.id,
                    role=TeamRole.MEMBER,
                )
            )
            db_session.flush()


class TestAudit:
    def test_sensitive_actions_are_recorded_and_readable_by_admins(
        self, client: TestClient, factory: Factory
    ) -> None:
        organization, admin = factory.org_with_admin()
        create_team(client, organization, admin)
        client.post(
            org_url(organization.id, "/users"),
            json={"email": "x@example.test", "full_name": "X", "role": "agent"},
            headers=admin,
        )
        client.patch(org_url(organization.id), json={"name": "Renamed"}, headers=admin)

        page = client.get(org_url(organization.id, "/audit-events"), headers=admin).json()
        actions = [event["action"] for event in page["items"]]

        assert actions == [
            "organization.updated",
            "membership.invited",
            "team.created",
        ]  # newest first
        assert page["items"][0]["summary"]["after"] == {"name": "Renamed"}
        assert page["items"][0]["request_id"]

    def test_audit_filter_and_pagination(self, client: TestClient, factory: Factory) -> None:
        organization, admin = factory.org_with_admin()
        for name in ("A", "B", "C"):
            create_team(client, organization, admin, name=name)
        first = client.get(
            org_url(organization.id, "/audit-events"),
            params={"limit": 2, "action": "team.created"},
            headers=admin,
        ).json()
        second = client.get(
            org_url(organization.id, "/audit-events"),
            params={"limit": 2, "action": "team.created", "before": first["next_cursor"]},
            headers=admin,
        ).json()
        assert len(first["items"]) == 2
        assert len(second["items"]) == 1
        assert second["next_cursor"] is None

    def test_agents_cannot_read_the_audit_trail(self, client: TestClient, factory: Factory) -> None:
        organization = factory.organization()
        agent = factory.login(factory.member(organization, OrganizationRole.AGENT))
        assert (
            client.get(org_url(organization.id, "/audit-events"), headers=agent).status_code == 403
        )

    def test_audit_events_are_append_only(self, factory: Factory, db_session: Session) -> None:
        organization = factory.organization()
        factory.member(organization, OrganizationRole.ADMIN)
        with platform_scope(db_session):
            db_session.add(
                AuditEvent(
                    organization_id=organization.id, actor_type="system", action="test.event"
                )
            )
            db_session.flush()
        with pytest.raises(DBAPIError, match="append-only"), platform_scope(db_session):
            db_session.execute(update(AuditEvent).values(action="tampered"))
