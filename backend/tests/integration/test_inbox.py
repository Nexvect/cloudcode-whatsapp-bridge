"""Phase 6 end to end: team routing, who sees which conversation, assignment, takeover, notes,
history, and the live updates stream (spec section 10; roadmap Phase 6).

Uses the messaging ``env`` (an organization with a connected number on the fake Meta). The
customer writes through signed webhooks, the test plays the webhook worker.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.tenancy import platform_scope
from app.infrastructure import realtime
from app.infrastructure.redis import get_redis
from app.modules.identity.models import (
    MembershipStatus,
    OrganizationMembership,
    OrganizationRole,
    User,
)
from app.modules.messaging.routes import stream_sessions
from app.modules.organizations.models import Organization
from tests.integration.test_messaging import CUSTOMER, Env
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration


@dataclass
class Published:
    messages: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def publish(self, channel: str, message: str) -> int:
        self.messages.append((channel, json.loads(message)))
        return 1

    def types(self) -> list[str]:
        return [message["type"] for _, message in self.messages]


@pytest.fixture
def published() -> Iterator[Published]:
    recorder = Published()
    realtime.set_publisher_factory(lambda: recorder)
    try:
        yield recorder
    finally:
        realtime.set_publisher_factory(None)


@dataclass
class Inbox:
    env: Env
    factory: Factory
    organization: Organization
    support: str  # the default team
    sales: str

    @property
    def client(self) -> TestClient:
        return self.env.client

    @property
    def admin(self) -> dict[str, str]:
        return self.env.headers

    def url(self, path: str) -> str:
        return self.env.url(path)

    def person(
        self, role: OrganizationRole, *, team: str | None = None, team_role: str = "member"
    ) -> tuple[User, dict[str, str]]:
        user = self.factory.member(self.organization, role)
        if team is not None:
            self.join(team, user, team_role)
        return user, self.factory.login(user)

    def join(self, team: str, user: User, team_role: str = "member") -> None:
        response = self.client.post(
            self.url(f"/teams/{team}/members"),
            json={"user_id": str(user.id), "role": team_role},
            headers=self.admin,
        )
        assert response.status_code == 201, response.text

    def leave(self, team: str, user: User) -> None:
        response = self.client.delete(
            self.url(f"/teams/{team}/members/{user.id}"), headers=self.admin
        )
        assert response.status_code == 204, response.text

    def customer_writes(self, body: str, *, wamid: str, wa_id: str = CUSTOMER) -> str:
        assert self.env.customer_says(body, wamid=wamid, wa_id=wa_id).status_code == 200
        self.env.process_webhooks()
        listed = self.client.get(self.url("/conversations"), headers=self.admin).json()["items"]
        return str(next(c["id"] for c in listed if c["customer"]["identifier_value"] == wa_id))

    def get(self, conversation_id: str, headers: dict[str, str]) -> Any:
        return self.client.get(self.url(f"/conversations/{conversation_id}"), headers=headers)

    def ids(self, headers: dict[str, str], **params: str) -> set[str]:
        response = self.client.get(self.url("/conversations"), headers=headers, params=params)
        assert response.status_code == 200, response.text
        return {item["id"] for item in response.json()["items"]}

    def put(
        self, conversation_id: str, what: str, body: dict[str, Any], headers: dict[str, str]
    ) -> httpx.Response:
        return self.client.put(
            self.url(f"/conversations/{conversation_id}/{what}"), json=body, headers=headers
        )

    def post(
        self, conversation_id: str, what: str, headers: dict[str, str], **kwargs: Any
    ) -> httpx.Response:
        return self.client.post(
            self.url(f"/conversations/{conversation_id}/{what}"), headers=headers, **kwargs
        )

    def events(self, conversation_id: str) -> list[dict[str, Any]]:
        response = self.client.get(
            self.url(f"/conversations/{conversation_id}/events"), headers=self.admin
        )
        assert response.status_code == 200, response.text
        return list(reversed(response.json()["items"]))  # oldest first


def _team(env: Env, name: str, *, default: bool = False) -> str:
    response = env.client.post(
        env.url("/teams"), json={"name": name, "is_default": default}, headers=env.headers
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@pytest.fixture
def inbox(env: Env, factory: Factory) -> Inbox:
    with platform_scope(env.db):
        organization = env.db.get(Organization, env.organization_id)
    assert organization is not None
    support = _team(env, "Support", default=True)
    sales = _team(env, "Sales")
    return Inbox(env=env, factory=factory, organization=organization, support=support, sales=sales)


# --- routing -------------------------------------------------------------------------------------


class TestRouting:
    def test_new_conversation_goes_to_the_default_team(self, inbox: Inbox) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.R1")
        conversation = inbox.get(conversation_id, inbox.admin).json()
        assert conversation["team_id"] == inbox.support
        assert conversation["team_name"] == "Support"
        assert conversation["assignee_user_id"] is None
        created = inbox.events(conversation_id)[0]
        assert created["event_type"] == "created"
        assert created["actor_type"] == "system"
        assert created["reason"] == "routed_to_default_team"

    def test_without_a_default_team_only_admins_see_it(self, env: Env, factory: Factory) -> None:
        with platform_scope(env.db):
            organization = env.db.get(Organization, env.organization_id)
        assert organization is not None
        support = _team(env, "Support")  # not the default
        agent = factory.member(organization, OrganizationRole.AGENT)
        env.client.post(
            env.url(f"/teams/{support}/members"),
            json={"user_id": str(agent.id)},
            headers=env.headers,
        )
        conversation_id = env.open_conversation()
        assert (
            env.client.get(
                env.url(f"/conversations/{conversation_id}"), headers=env.headers
            ).json()["team_id"]
            is None
        )
        agent_headers = factory.login(agent)
        assert (
            env.client.get(
                env.url(f"/conversations/{conversation_id}"), headers=agent_headers
            ).status_code
            == 404
        )

    def test_a_resolved_conversation_reopens_when_the_customer_writes(self, inbox: Inbox) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.R2")
        resolved = inbox.put(conversation_id, "status", {"status": "resolved"}, inbox.admin)
        assert resolved.json()["status"] == "resolved"
        inbox.customer_writes("one more thing", wamid="wamid.R3")
        conversation = inbox.get(conversation_id, inbox.admin).json()
        assert conversation["status"] == "open"
        assert conversation["team_id"] == inbox.support  # it keeps its team
        assert [e["event_type"] for e in inbox.events(conversation_id)] == [
            "created",
            "status_changed",
            "reopened",
        ]

    def test_pending_goes_back_to_open_on_a_reply(self, inbox: Inbox) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.R4")
        inbox.put(conversation_id, "status", {"status": "pending"}, inbox.admin)
        inbox.customer_writes("here is the photo", wamid="wamid.R5")
        assert inbox.get(conversation_id, inbox.admin).json()["status"] == "open"

    def test_a_reopened_conversation_drops_an_assignee_who_left_the_team(
        self, inbox: Inbox
    ) -> None:
        agent, _ = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.R6")
        inbox.put(conversation_id, "assignee", {"assignee_user_id": str(agent.id)}, inbox.admin)
        inbox.put(conversation_id, "status", {"status": "resolved"}, inbox.admin)
        inbox.leave(inbox.support, agent)
        inbox.customer_writes("again", wamid="wamid.R7")
        conversation = inbox.get(conversation_id, inbox.admin).json()
        assert conversation["assignee_user_id"] is None
        assert inbox.events(conversation_id)[-1]["reason"] == "assignee_no_longer_available"


# --- who sees what -------------------------------------------------------------------------------


class TestVisibility:
    def test_each_role_sees_its_own_part_of_the_inbox(self, inbox: Inbox) -> None:
        first = inbox.customer_writes("hi", wamid="wamid.V1", wa_id="923001111111")
        second = inbox.customer_writes("hi", wamid="wamid.V2", wa_id="923002222222")
        support_agent, support_headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        other_agent, other_headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        _, sales_headers = inbox.person(OrganizationRole.AGENT, team=inbox.sales)
        _, manager_headers = inbox.person(
            OrganizationRole.MANAGER, team=inbox.support, team_role="manager"
        )
        _, sales_manager_headers = inbox.person(
            OrganizationRole.MANAGER, team=inbox.sales, team_role="manager"
        )
        _, no_team_headers = inbox.person(OrganizationRole.AGENT)

        # Both start unassigned in Support's queue.
        assert inbox.ids(support_headers) == {first, second}
        assert inbox.ids(other_headers) == {first, second}
        assert inbox.ids(sales_headers) == set()
        assert inbox.ids(no_team_headers) == set()

        claimed = inbox.put(
            first, "assignee", {"assignee_user_id": str(support_agent.id)}, support_headers
        )
        assert claimed.status_code == 200, claimed.text
        assert claimed.json()["assignee_name"] == "Test Person"

        assert inbox.ids(support_headers) == {first, second}
        assert inbox.ids(other_headers) == {second}  # a teammate's conversation is theirs
        assert inbox.get(first, other_headers).status_code == 404
        assert inbox.ids(manager_headers) == {first, second}  # managers see the whole team
        assert inbox.ids(sales_manager_headers) == set()
        assert inbox.ids(inbox.admin) == {first, second}
        assert inbox.get(first, sales_headers).status_code == 404
        assert other_agent  # used for its headers only

    def test_leaving_the_team_hides_its_conversations_at_once(self, inbox: Inbox) -> None:
        agent, headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.V3")
        inbox.put(conversation_id, "assignee", {"assignee_user_id": str(agent.id)}, headers)
        assert inbox.get(conversation_id, headers).status_code == 200
        inbox.leave(inbox.support, agent)
        assert inbox.get(conversation_id, headers).status_code == 404
        assert inbox.ids(headers) == set()
        messages = inbox.client.get(
            inbox.url(f"/conversations/{conversation_id}/messages"), headers=headers
        )
        assert messages.status_code == 404

    def test_filters(self, inbox: Inbox) -> None:
        agent, headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        mine = inbox.customer_writes("hi", wamid="wamid.F1", wa_id="923003333333")
        open_one = inbox.customer_writes("hi", wamid="wamid.F2", wa_id="923004444444")
        inbox.put(mine, "assignee", {"assignee_user_id": str(agent.id)}, headers)
        inbox.put(open_one, "status", {"status": "pending"}, headers)
        assert inbox.ids(headers, assignee="me") == {mine}
        assert inbox.ids(headers, assignee="unassigned") == {open_one}
        assert inbox.ids(inbox.admin, assignee=str(agent.id)) == {mine}
        assert inbox.ids(headers, status="pending") == {open_one}
        assert inbox.ids(inbox.admin, team_id=inbox.sales) == set()
        inbox.post(mine, "read", headers)
        assert inbox.ids(headers, unread="true") == {open_one}
        bad = inbox.client.get(
            inbox.url("/conversations"), headers=headers, params={"assignee": "someone"}
        )
        assert bad.status_code == 422

    def test_mark_read(self, inbox: Inbox) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.F3")
        inbox.customer_writes("hello?", wamid="wamid.F4")
        assert inbox.get(conversation_id, inbox.admin).json()["unread_count"] == 2
        assert inbox.post(conversation_id, "read", inbox.admin).json()["unread_count"] == 0


# --- assignment and teams ------------------------------------------------------------------------


class TestAssignment:
    def test_agents_can_only_claim_or_release(self, inbox: Inbox) -> None:
        agent, headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        teammate, _ = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.A1")

        give = inbox.put(
            conversation_id, "assignee", {"assignee_user_id": str(teammate.id)}, headers
        )
        assert give.status_code == 403
        assert give.json()["error"]["details"]["reason"] == "agents_claim_or_release_only"

        claim = inbox.put(conversation_id, "assignee", {"assignee_user_id": str(agent.id)}, headers)
        assert claim.status_code == 200
        release = inbox.put(conversation_id, "assignee", {"assignee_user_id": None}, headers)
        assert release.status_code == 200
        assert release.json()["assignee_user_id"] is None
        assert [e["event_type"] for e in inbox.events(conversation_id)][-2:] == [
            "assigned",
            "unassigned",
        ]

    def test_managers_assign_within_their_team(self, inbox: Inbox) -> None:
        manager, headers = inbox.person(
            OrganizationRole.MANAGER, team=inbox.support, team_role="manager"
        )
        agent, _ = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        outsider, _ = inbox.person(OrganizationRole.AGENT, team=inbox.sales)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.A2")

        ok = inbox.put(conversation_id, "assignee", {"assignee_user_id": str(agent.id)}, headers)
        assert ok.status_code == 200, ok.text
        wrong_team = inbox.put(
            conversation_id, "assignee", {"assignee_user_id": str(outsider.id)}, headers
        )
        assert wrong_team.status_code == 422
        assert wrong_team.json()["error"]["details"]["reason"] == "not_in_team"
        stranger = inbox.factory.member(inbox.factory.organization(), OrganizationRole.AGENT)
        not_member = inbox.put(
            conversation_id, "assignee", {"assignee_user_id": str(stranger.id)}, headers
        )
        assert not_member.json()["error"]["details"]["reason"] == "not_an_active_member"
        assert manager

    def test_moving_teams_unassigns_someone_not_in_the_new_team(self, inbox: Inbox) -> None:
        _, manager_headers = inbox.person(
            OrganizationRole.MANAGER, team=inbox.support, team_role="manager"
        )
        agent, agent_headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        _, sales_headers = inbox.person(OrganizationRole.AGENT, team=inbox.sales)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.A3")
        inbox.put(conversation_id, "assignee", {"assignee_user_id": str(agent.id)}, agent_headers)

        not_allowed = inbox.put(conversation_id, "team", {"team_id": inbox.sales}, agent_headers)
        assert not_allowed.status_code == 403

        moved = inbox.put(conversation_id, "team", {"team_id": inbox.sales}, manager_headers)
        assert moved.status_code == 200, moved.text
        assert moved.json()["team_id"] == inbox.sales
        assert moved.json()["assignee_user_id"] is None
        assert inbox.get(conversation_id, agent_headers).status_code == 404
        assert inbox.get(conversation_id, sales_headers).status_code == 200
        assert inbox.get(conversation_id, manager_headers).status_code == 404  # not their team
        assert [e["event_type"] for e in inbox.events(conversation_id)][-2:] == [
            "team_changed",
            "unassigned",
        ]

    def test_unknown_team(self, inbox: Inbox) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.A4")
        response = inbox.put(
            conversation_id,
            "team",
            {"team_id": "00000000-0000-0000-0000-000000000000"},
            inbox.admin,
        )
        assert response.status_code == 404


# --- manual takeover -----------------------------------------------------------------------------


class TestTakeover:
    def test_a_person_replying_pauses_automation_until_resumed(self, inbox: Inbox) -> None:
        agent, headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.T1")
        assert inbox.get(conversation_id, headers).json()["automation_state"] == "active"

        reply = inbox.client.post(
            inbox.url(f"/conversations/{conversation_id}/messages"),
            json={"message": {"type": "text", "text": "Hello, I can help"}},
            headers=headers,
        )
        assert reply.status_code == 202, reply.text
        conversation = inbox.get(conversation_id, headers).json()
        assert conversation["automation_state"] == "paused_for_manual"
        assert conversation["automation_paused_at"] is not None
        paused = inbox.events(conversation_id)[-1]
        assert paused["event_type"] == "automation_paused"
        assert paused["reason"] == "agent_replied"
        assert paused["actor_user_id"] == str(agent.id)

        # Another reply does not record a second pause; resuming is explicit.
        inbox.client.post(
            inbox.url(f"/conversations/{conversation_id}/messages"),
            json={"message": {"type": "text", "text": "Anything else?"}},
            headers=headers,
        )
        resumed = inbox.post(conversation_id, "resume-automation", headers)
        assert resumed.json()["automation_state"] == "active"
        kinds = [e["event_type"] for e in inbox.events(conversation_id)]
        assert kinds.count("automation_paused") == 1
        assert kinds[-1] == "automation_resumed"

    def test_explicit_takeover(self, inbox: Inbox) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.T2")
        first = inbox.post(conversation_id, "takeover", inbox.admin)
        again = inbox.post(conversation_id, "takeover", inbox.admin)
        assert first.json()["automation_state"] == again.json()["automation_state"]
        assert [e["reason"] for e in inbox.events(conversation_id)][-1] == "manual_takeover"
        assert [e["event_type"] for e in inbox.events(conversation_id)].count(
            "automation_paused"
        ) == 1

    def test_agents_cannot_reply_in_conversations_they_cannot_see(self, inbox: Inbox) -> None:
        _, sales_headers = inbox.person(OrganizationRole.AGENT, team=inbox.sales)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.T3")
        reply = inbox.client.post(
            inbox.url(f"/conversations/{conversation_id}/messages"),
            json={"message": {"type": "text", "text": "Not mine"}},
            headers=sales_headers,
        )
        assert reply.status_code == 404

    def test_agents_can_list_templates_but_not_the_accounts(self, inbox: Inbox) -> None:
        _, agent_headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        templates = inbox.client.get(inbox.url("/whatsapp/templates"), headers=agent_headers)
        assert templates.status_code == 200
        accounts = inbox.client.get(inbox.url("/whatsapp/connections"), headers=agent_headers)
        assert accounts.status_code == 403


# --- notes ---------------------------------------------------------------------------------------


class TestNotes:
    def test_notes_are_kept_and_listed_newest_first(self, inbox: Inbox) -> None:
        agent, headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.N1")
        first = inbox.post(conversation_id, "notes", headers, json={"body": "  VIP customer  "})
        assert first.status_code == 201, first.text
        assert first.json()["body"] == "VIP customer"
        assert first.json()["author_user_id"] == str(agent.id)
        inbox.post(conversation_id, "notes", headers, json={"body": "Asked about refund"})
        listed = inbox.client.get(
            inbox.url(f"/conversations/{conversation_id}/notes"), headers=headers
        ).json()["items"]
        assert [n["body"] for n in listed] == ["Asked about refund", "VIP customer"]
        assert listed[0]["author_name"] == "Test Person"

        empty = inbox.post(conversation_id, "notes", headers, json={"body": "   "})
        assert empty.status_code == 422


# --- other organizations -------------------------------------------------------------------------


class TestCrossTenant:
    def test_another_organizations_admin_sees_nothing(self, inbox: Inbox, factory: Factory) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.X1")
        inbox.post(conversation_id, "notes", inbox.admin, json={"body": "private"})
        other_org, other_admin = factory.org_with_admin()

        # Through the other organization's URL: the conversation does not exist there.
        def other(path: str) -> str:
            return org_url(other_org.id, f"/conversations/{conversation_id}{path}")

        client = inbox.client
        assert client.get(other(""), headers=other_admin).status_code == 404
        assert client.get(other("/notes"), headers=other_admin).status_code == 404
        assert client.get(other("/events"), headers=other_admin).status_code == 404
        assert client.get(other("/messages"), headers=other_admin).status_code == 404
        for path, body in [
            ("/status", {"status": "resolved"}),
            ("/assignee", {"assignee_user_id": None}),
            ("/team", {"team_id": inbox.support}),
        ]:
            assert client.put(other(path), json=body, headers=other_admin).status_code == 404
        for path in ("/takeover", "/resume-automation", "/read"):
            assert client.post(other(path), headers=other_admin).status_code == 404
        assert (
            client.post(other("/notes"), json={"body": "x"}, headers=other_admin).status_code == 404
        )
        assert (
            client.get(org_url(other_org.id, "/conversations"), headers=other_admin).json()["items"]
            == []
        )

        # Through this organization's URL: not a member, so nothing at all.
        assert inbox.get(conversation_id, other_admin).status_code == 404
        ticket = client.post(inbox.url("/inbox/stream-tickets"), headers=other_admin)
        assert ticket.status_code == 404

        # And the original is untouched.
        conversation = inbox.get(conversation_id, inbox.admin).json()
        assert conversation["status"] == "open"


# --- live updates --------------------------------------------------------------------------------


class TestHints:
    def test_hints_are_published_after_commit_without_content(
        self, inbox: Inbox, published: Published
    ) -> None:
        conversation_id = inbox.customer_writes("my secret order number", wamid="wamid.H1")
        assert "conversation.message" in published.types()
        channel, hint = published.messages[-1]
        assert channel == f"realtime:org:{inbox.env.organization_id}"
        assert hint["entity_id"] == conversation_id
        assert hint["team_ids"] == [inbox.support]
        assert "secret" not in json.dumps(hint)

        published.messages.clear()
        inbox.post(conversation_id, "notes", inbox.admin, json={"body": "private note"})
        assert published.types() == ["conversation.note"]
        assert "private" not in json.dumps(published.messages)

    def test_a_rolled_back_change_publishes_nothing(
        self, inbox: Inbox, published: Published, db_session: Session
    ) -> None:
        conversation_id = inbox.customer_writes("hi", wamid="wamid.H2")
        published.messages.clear()
        realtime.queue_hint(
            db_session,
            realtime.Hint(
                organization_id=inbox.env.organization_id,
                type="conversation.updated",
                entity_id=UUID(conversation_id),
            ),
        )
        db_session.rollback()
        inbox.post(conversation_id, "read", inbox.admin)  # the next commit
        ((_, hint),) = published.messages  # only its own hint: the dropped one never goes out
        assert hint["team_ids"] == [inbox.support]

    def test_reassignment_tells_the_previous_assignee(
        self, inbox: Inbox, published: Published
    ) -> None:
        _, manager_headers = inbox.person(
            OrganizationRole.MANAGER, team=inbox.support, team_role="manager"
        )
        first, _ = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        second, _ = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hi", wamid="wamid.H3")
        inbox.put(conversation_id, "assignee", {"assignee_user_id": str(first.id)}, manager_headers)
        published.messages.clear()
        inbox.put(
            conversation_id, "assignee", {"assignee_user_id": str(second.id)}, manager_headers
        )
        ((_, hint),) = published.messages
        assert set(hint["user_ids"]) == {str(first.id), str(second.id)}
        assert hint["team_wide"] is False


class TestStreamTickets:
    def test_a_ticket_works_once(self, inbox: Inbox) -> None:
        response = inbox.client.post(inbox.url("/inbox/stream-tickets"), headers=inbox.admin)
        assert response.status_code == 201, response.text
        ticket = response.json()["ticket"]
        claims = realtime.consume_ticket(get_redis(), ticket)
        assert claims is not None
        assert claims["organization_id"] == str(inbox.env.organization_id)
        assert realtime.consume_ticket(get_redis(), ticket) is None

    def test_bad_tickets_are_refused(self, inbox: Inbox, factory: Factory) -> None:
        url = inbox.url("/inbox/stream")
        assert inbox.client.get(url, params={"ticket": "nope"}).status_code == 401
        assert inbox.client.get(url).status_code == 422
        other_org, other_admin = factory.org_with_admin()
        other_ticket = inbox.client.post(
            org_url(other_org.id, "/inbox/stream-tickets"), headers=other_admin
        ).json()["ticket"]
        wrong_org = inbox.client.get(url, params={"ticket": other_ticket})
        assert wrong_org.status_code == 401
        assert wrong_org.json()["error"]["code"] == "STREAM_TICKET_INVALID"

    def test_a_ticket_from_someone_who_has_since_left_is_refused(
        self, inbox: Inbox, db_session: Session, app: FastAPI
    ) -> None:
        app.dependency_overrides[stream_sessions] = lambda: lambda: nullcontext(db_session)
        agent, headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        ticket = inbox.client.post(inbox.url("/inbox/stream-tickets"), headers=headers).json()[
            "ticket"
        ]
        with platform_scope(db_session):
            db_session.execute(
                update(OrganizationMembership)
                .where(
                    OrganizationMembership.organization_id == inbox.env.organization_id,
                    OrganizationMembership.user_id == agent.id,
                )
                .values(status=MembershipStatus.DEACTIVATED)
            )
            db_session.flush()
        response = inbox.client.get(inbox.url("/inbox/stream"), params={"ticket": ticket})
        assert response.status_code == 401

    def test_tickets_expire(self) -> None:
        redis = get_redis()
        issued = realtime.issue_ticket(redis, {"user_id": "x"}, ttl_seconds=1)
        time.sleep(1.2)
        assert realtime.consume_ticket(redis, issued.ticket) is None


class TestStream:
    def test_the_stream_sends_only_hints_this_person_may_see(
        self, inbox: Inbox, app: FastAPI, db_session: Session, settings: Settings
    ) -> None:
        agent, headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        configured = inbox.env.settings.model_copy(
            update={
                "inbox_stream_max_seconds": 1.5,
                "inbox_stream_heartbeat_seconds": 0.5,
                "inbox_stream_recheck_seconds": 60.0,
            }
        )
        app.dependency_overrides[get_settings] = lambda: configured
        app.dependency_overrides[stream_sessions] = lambda: lambda: nullcontext(db_session)
        org = inbox.env.organization_id
        visible = realtime.Hint(
            organization_id=org,
            type="conversation.message",
            entity_id=UUID(int=1),
            team_ids=frozenset({UUID(inbox.support)}),
            team_wide=True,
        )
        hidden = realtime.Hint(
            organization_id=org,
            type="conversation.message",
            entity_id=UUID(int=2),
            team_ids=frozenset({UUID(inbox.sales)}),
            team_wide=True,
        )

        def publish() -> None:
            realtime.publish_now([visible, hidden])

        timers = [threading.Timer(delay, publish) for delay in (0.3, 0.6, 0.9)]
        ticket = inbox.client.post(inbox.url("/inbox/stream-tickets"), headers=headers).json()[
            "ticket"
        ]
        for timer in timers:
            timer.start()
        try:
            response = inbox.client.get(inbox.url("/inbox/stream"), params={"ticket": ticket})
        finally:
            for timer in timers:
                timer.cancel()
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse(response.text)
        assert events[0] == ("ready", {})
        hints = [data for name, data in events if name == "hint"]
        assert hints, response.text
        assert {hint["entity_id"] for hint in hints} == {str(UUID(int=1))}
        assert set(hints[0]) == {"id", "type", "entity_id", "ts"}  # no team or user IDs
        assert events[-1] == ("end", {"reason": "reconnect"})
        assert agent

        # The ticket is spent.
        again = inbox.client.get(inbox.url("/inbox/stream"), params={"ticket": ticket})
        assert again.status_code == 401


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in text.split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = json.loads(line.removeprefix("data: "))
        if name is not None:
            events.append((name, data or {}))
    return events
