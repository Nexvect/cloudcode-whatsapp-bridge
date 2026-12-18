"""Phase 9: notifications, reports, support access, the platform console, audit search, metrics."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select, update

from app.core.config import Settings, get_settings
from app.core.time import utcnow
from app.db.tenancy import platform_scope
from app.infrastructure.audit import AuditEvent
from app.infrastructure.outbox import EventEnvelope, OutboxEvent, OutboxStatus, add_event
from app.modules.automation import NOTIFICATION_REQUESTED
from app.modules.bulk import RUN_AUTO_PAUSED
from app.modules.identity.models import OrganizationRole, PlatformRole, SupportAccessGrant
from app.modules.messaging import CONVERSATION_ASSIGNED
from app.modules.notifications.consumers import (
    on_automation_notify,
    on_bulk_run_auto_paused,
    on_connection_needs_attention,
    on_conversation_assigned,
    send_notification_email,
)
from app.modules.notifications.events import EMAIL_REQUESTED
from app.modules.operations.metrics import CELERY_QUEUES
from app.modules.webhooks import WebhookProcessingState
from app.modules.whatsapp_accounts import CONNECTION_NEEDS_ATTENTION
from app.workers.queues import QueueName
from tests.integration.test_automation import _org
from tests.integration.test_identity_emails import FakeSender
from tests.integration.test_inbox import Inbox
from tests.integration.test_messaging import Env
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration


def latest_envelope(env: Env, event_type: str) -> EventEnvelope:
    with platform_scope(env.db):
        event = env.db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.event_type == event_type)
            .order_by(OutboxEvent.id.desc())
        ).first()
    assert event is not None, f"no {event_type} event"
    return EventEnvelope.from_event(event)


def notifications(env: Env, headers: dict[str, str], organization_id: UUID | None = None) -> Any:
    response = env.client.get(
        org_url(organization_id or env.organization_id, "/notifications"), headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def raw_event(env: Env, event_type: str, payload: dict[str, Any], org: UUID | None = None) -> Any:
    event = add_event(
        env.db,
        event_type=event_type,
        aggregate_type="test",
        aggregate_id=uuid4(),
        payload=payload,
        organization_id=org or env.organization_id,
    )
    env.db.flush()
    return EventEnvelope.from_event(event)


# --- notifications -------------------------------------------------------------------------------


class TestNotifications:
    def test_assignment_notifies_the_assignee_once(self, inbox: Inbox) -> None:
        env = inbox.env
        agent, agent_headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hello", wamid="wamid.N1")
        assigned = inbox.put(
            conversation_id, "assignee", {"assignee_user_id": str(agent.id)}, inbox.admin
        )
        assert assigned.status_code == 200, assigned.text

        envelope = latest_envelope(env, CONVERSATION_ASSIGNED)
        assert on_conversation_assigned(env.db, envelope) == 1
        assert on_conversation_assigned(env.db, envelope) == 0  # redelivered: nothing twice
        env.db.commit()

        items = notifications(env, agent_headers)
        assert [item["kind"] for item in items] == ["conversation.assigned"]
        assert items[0]["link"] == f"/inbox/?id={conversation_id}"
        assert items[0]["read_at"] is None
        assert notifications(env, inbox.admin) == []  # the person who assigned is not told
        count = env.client.get(env.url("/notifications/unread-count"), headers=agent_headers)
        assert count.json() == {"unread": 1}

        read = env.client.post(
            env.url(f"/notifications/{items[0]['id']}/read"), headers=agent_headers
        )
        assert read.status_code == 200 and read.json()["read_at"] is not None
        count = env.client.get(env.url("/notifications/unread-count"), headers=agent_headers)
        assert count.json() == {"unread": 0}
        # Someone else cannot mark my notification read.
        other = env.client.post(
            env.url(f"/notifications/{items[0]['id']}/read"), headers=inbox.admin
        )
        assert other.status_code == 404

    def test_assigning_yourself_sends_nothing(self, inbox: Inbox) -> None:
        env = inbox.env
        agent, agent_headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        conversation_id = inbox.customer_writes("hello", wamid="wamid.N2")
        before = env.db.scalar(select(OutboxEvent.id).order_by(OutboxEvent.id.desc()))
        response = inbox.put(
            conversation_id, "assignee", {"assignee_user_id": str(agent.id)}, agent_headers
        )
        assert response.status_code == 200, response.text
        with platform_scope(env.db):
            newer = env.db.scalars(
                select(OutboxEvent.event_type).where(OutboxEvent.id > before)
            ).all()
        assert CONVERSATION_ASSIGNED not in newer

    def test_automation_notify_reaches_people_and_team_members_only_in_this_org(
        self, inbox: Inbox, factory: Factory
    ) -> None:
        env = inbox.env
        person, person_headers = inbox.person(OrganizationRole.AGENT)
        _, teammate_headers = inbox.person(OrganizationRole.AGENT, team=inbox.sales)
        other_org, other_headers = factory.org_with_admin()
        outsider = factory.member(other_org, OrganizationRole.ADMIN)
        envelope = raw_event(
            env,
            NOTIFICATION_REQUESTED,
            {
                "user_ids": [str(person.id), str(outsider.id), "not-a-uuid"],
                "team_ids": [inbox.sales],
                "message": "VIP customer is waiting",
            },
        )
        assert on_automation_notify(env.db, envelope) == 2
        env.db.commit()
        assert notifications(env, person_headers)[0]["body"] == "VIP customer is waiting"
        assert len(notifications(env, teammate_headers)) == 1
        outsider_headers = factory.login(outsider)
        assert notifications(env, outsider_headers, other_org.id) == []
        # ...and the outsider cannot read this organization's notifications at all.
        response = env.client.get(env.url("/notifications"), headers=other_headers)
        assert response.status_code in (403, 404)

    def test_bulk_auto_pause_notifies_admins_and_emails_by_default(self, env: Env) -> None:
        envelope = raw_event(env, RUN_AUTO_PAUSED, {"run_id": str(uuid4()), "reason": "quality"})
        assert on_bulk_run_auto_paused(env.db, envelope) == 1  # the one admin
        env.db.commit()
        items = notifications(env, env.headers)
        assert items[0]["kind"] == "bulk.run_auto_paused"
        assert items[0]["link"].startswith("/bulk-messaging/run/?id=")

        email = latest_envelope(env, EMAIL_REQUESTED)
        sender = FakeSender()
        assert send_notification_email(env.db, email, settings=env.settings, sender=sender)
        assert not send_notification_email(env.db, email, settings=env.settings, sender=sender)
        assert len(sender.sent) == 1
        assert "paused automatically" in sender.sent[0].subject

    def test_preferences_turn_kinds_off(self, env: Env) -> None:
        prefs = env.client.get(env.url("/notifications/preferences"), headers=env.headers)
        assert prefs.status_code == 200
        by_kind = {item["kind"]: item for item in prefs.json()}
        assert by_kind["connection.needs_attention"]["email"] is True
        assert by_kind["conversation.assigned"]["email"] is False
        changed = env.client.put(
            env.url("/notifications/preferences"),
            json={
                "preferences": [
                    {"kind": "connection.needs_attention", "in_app": False, "email": False}
                ]
            },
            headers=env.headers,
        )
        assert changed.status_code == 200, changed.text
        envelope = raw_event(
            env,
            CONNECTION_NEEDS_ATTENTION,
            {"connection_id": str(uuid4()), "state": "action_required", "error_code": "190"},
        )
        before = env.db.scalar(select(OutboxEvent.id).order_by(OutboxEvent.id.desc()))
        assert on_connection_needs_attention(env.db, envelope) == 0
        env.db.commit()
        assert notifications(env, env.headers) == []
        with platform_scope(env.db):
            emails = env.db.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.id > before, OutboxEvent.event_type == EMAIL_REQUESTED
                )
            ).all()
        assert emails == []

    def test_event_for_another_organization_notifies_nobody_here(
        self, env: Env, factory: Factory
    ) -> None:
        other_org, _ = factory.org_with_admin()
        envelope = raw_event(
            env,
            CONVERSATION_ASSIGNED,
            {
                "conversation_id": str(uuid4()),
                "assignee_user_id": str(factory.member(_org(env), OrganizationRole.AGENT).id),
                "actor_user_id": None,
            },
            org=other_org.id,
        )
        assert on_conversation_assigned(env.db, envelope) == 0


# --- reports -------------------------------------------------------------------------------------


class TestReports:
    def test_inbox_report_counts_and_is_tenant_scoped(self, env: Env, factory: Factory) -> None:
        conversation_id = env.open_conversation()
        reply = env.reply(conversation_id, {"type": "text", "text": "Hi there"})
        assert reply.status_code in (200, 201, 202), reply.text
        response = env.client.get(env.url("/reports/inbox"), headers=env.headers)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["opened"] == 1
        assert report["inbound_messages"] >= 1
        assert report["outbound_messages"] >= 1
        assert report["first_response"]["count"] == 1
        assert report["period"]["timezone"]

        other_org, other_headers = factory.org_with_admin()
        mine = env.client.get(env.url("/reports/inbox"), headers=other_headers)
        assert mine.status_code in (403, 404)
        theirs = env.client.get(org_url(other_org.id, "/reports/inbox"), headers=other_headers)
        assert theirs.status_code == 200
        assert theirs.json()["opened"] == 0

    def test_period_is_limited(self, env: Env) -> None:
        response = env.client.get(
            env.url("/reports/inbox"),
            params={"first_day": "2026-01-01", "last_day": "2026-12-01"},
            headers=env.headers,
        )
        assert response.status_code == 422
        backwards = env.client.get(
            env.url("/reports/inbox"),
            params={"first_day": "2026-02-01", "last_day": "2026-01-01"},
            headers=env.headers,
        )
        assert backwards.status_code == 422

    def test_bulk_and_automation_reports_answer_when_empty(self, env: Env) -> None:
        bulk = env.client.get(env.url("/reports/bulk"), headers=env.headers)
        assert bulk.status_code == 200, bulk.text
        assert bulk.json()["runs"] == []
        automation = env.client.get(env.url("/reports/automation"), headers=env.headers)
        assert automation.status_code == 200, automation.text
        assert automation.json()["rules"] == []

    def test_agents_cannot_read_reports(self, inbox: Inbox) -> None:
        _, agent_headers = inbox.person(OrganizationRole.AGENT, team=inbox.support)
        response = inbox.client.get(inbox.url("/reports/inbox"), headers=agent_headers)
        assert response.status_code == 403


# --- support access ------------------------------------------------------------------------------


class TestSupportAccess:
    @pytest.fixture
    def support(self, factory: Factory) -> dict[str, str]:
        return factory.login(factory.user(platform_role=PlatformRole.ADMIN_SUPPORT))

    def _open(self, env: Env, headers: dict[str, str], **extra: Any) -> Any:
        return env.client.post(
            "/api/v1/platform/support-access",
            json={
                "organization_id": str(env.organization_id),
                "reason": "Ticket 1234: messages not arriving",
                **extra,
            },
            headers=headers,
        )

    def test_grant_gives_read_only_access_and_is_audited(
        self, env: Env, support: dict[str, str]
    ) -> None:
        contacts = env.url("/contacts")
        assert env.client.get(contacts, headers=support).status_code == 404  # not a member
        opened = self._open(env, support, minutes=10_000)
        assert opened.status_code == 201, opened.text
        grant = opened.json()
        assert grant["active"] is True
        lasts = datetime.fromisoformat(grant["expires_at"]) - datetime.fromisoformat(
            grant["created_at"]
        )
        assert lasts <= timedelta(minutes=env.settings.support_access_max_minutes)

        assert env.client.get(contacts, headers=support).status_code == 200
        write = env.client.post(contacts, json={"display_name": "x", "phones": []}, headers=support)
        assert write.status_code in (403, 404)  # read-only: writes are refused as for outsiders
        assert self._open(env, support).status_code == 409  # one open grant at a time

        # The organization sees who looked and why, and can end it.
        listed = env.client.get(env.url("/support-access"), headers=env.headers)
        assert listed.status_code == 200
        assert listed.json()[0]["reason"] == "Ticket 1234: messages not arriving"
        audit = env.client.get(
            env.url("/audit-events"), params={"action": "support_access.*"}, headers=env.headers
        ).json()["items"]
        assert [event["action"] for event in audit] == ["support_access.opened"]

        ended = env.client.post(env.url(f"/support-access/{grant['id']}/end"), headers=env.headers)
        assert ended.status_code == 200 and ended.json()["active"] is False
        assert env.client.get(contacts, headers=support).status_code == 404  # not a member

    def test_expired_grant_stops_working(self, env: Env, support: dict[str, str]) -> None:
        grant = self._open(env, support).json()
        past = utcnow() - timedelta(hours=2)
        with platform_scope(env.db):
            env.db.execute(
                update(SupportAccessGrant)
                .where(SupportAccessGrant.id == UUID(grant["id"]))
                .values(created_at=past, expires_at=past + timedelta(minutes=30))
            )
        env.db.commit()
        assert env.client.get(env.url("/contacts"), headers=support).status_code == 404
        mine = env.client.get("/api/v1/platform/support-access", headers=support).json()
        assert mine[0]["active"] is False

    def test_org_admins_cannot_open_support_access(self, env: Env) -> None:
        assert self._open(env, env.headers).status_code == 403


# --- the platform console ------------------------------------------------------------------------


class TestPlatformConsole:
    @pytest.fixture
    def support(self, factory: Factory) -> dict[str, str]:
        return factory.login(factory.user(platform_role=PlatformRole.ADMIN_SUPPORT))

    @pytest.fixture
    def admin(self, factory: Factory) -> dict[str, str]:
        return factory.login(factory.user(platform_role=PlatformRole.SUPER_ADMIN))

    def test_overview_and_health_need_platform_permission(
        self, env: Env, support: dict[str, str]
    ) -> None:
        overview = env.client.get("/api/v1/platform/operations/overview", headers=env.headers)
        assert overview.status_code == 403
        overview = env.client.get("/api/v1/platform/operations/overview", headers=support)
        assert overview.status_code == 200, overview.text
        assert overview.json()["platform_sending_paused"] is False
        health = env.client.get("/api/v1/platform/operations/organizations", headers=support)
        assert health.status_code == 200, health.text
        mine = next(
            item for item in health.json()["items"] if item["id"] == str(env.organization_id)
        )
        assert mine["connections_by_state"] == {"active": 1}
        assert mine["numbers"] == 1

    def test_dead_events_are_listed_without_payload_and_replayed(
        self, env: Env, support: dict[str, str], admin: dict[str, str]
    ) -> None:
        with platform_scope(env.db):
            dead = OutboxEvent(
                event_type="test.event",
                aggregate_type="test",
                aggregate_id=uuid4(),
                organization_id=env.organization_id,
                payload={"secret": "never shown"},
                status=OutboxStatus.DEAD,
                attempts=8,
                last_error="boom",
            )
            env.db.add(dead)
            env.db.commit()
        listed = env.client.get("/api/v1/platform/operations/outbox-events", headers=support)
        assert listed.status_code == 200, listed.text
        assert [item["id"] for item in listed.json()["items"]] == [str(dead.id)]
        assert "never shown" not in listed.text and "payload" not in listed.text

        path = f"/api/v1/platform/operations/outbox-events/{dead.id}/replay"
        assert env.client.post(path, headers=support).status_code == 403  # read-only role
        replayed = env.client.post(path, headers=admin)
        assert replayed.status_code == 200, replayed.text
        assert replayed.json()["status"] == "pending"
        assert replayed.json()["attempts"] == 0
        assert env.client.post(path, headers=admin).status_code == 404  # no longer dead
        with platform_scope(env.db):
            actions = env.db.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_id == str(dead.id))
            ).all()
        assert actions == ["platform.outbox_event_replayed"]

    def test_unmapped_webhook_can_be_reprocessed(self, env: Env, admin: dict[str, str]) -> None:
        value = {
            "metadata": {"phone_number_id": "399999999999999"},
            "messages": [{"id": "wamid.U", "from": "1", "timestamp": "1700000000", "type": "text"}],
        }
        assert env.post_webhook(value).status_code == 200
        assert env.process_webhooks() == [WebhookProcessingState.UNMAPPED]
        listed = env.client.get("/api/v1/platform/operations/webhook-events", headers=admin)
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert [item["processing_state"] for item in items] == ["unmapped"]
        assert "wamid.U" not in listed.text
        again = env.client.post(
            f"/api/v1/platform/operations/webhook-events/{items[0]['id']}/reprocess",
            headers=admin,
        )
        assert again.status_code == 200, again.text
        assert again.json()["processing_state"] == "received"
        assert env.process_webhooks() == [WebhookProcessingState.UNMAPPED]

    def test_number_kill_switch(
        self, env: Env, support: dict[str, str], admin: dict[str, str]
    ) -> None:
        path = (
            f"/api/v1/platform/operations/organizations/{env.organization_id}"
            f"/phone-numbers/{env.phone.id}/pause"
        )
        body = {"reason": "quality dropped to red"}
        assert env.client.put(path, json=body, headers=support).status_code == 403
        paused = env.client.put(path, json=body, headers=admin)
        assert paused.status_code == 200, paused.text
        assert paused.json()["sending_paused"] is True
        env.db.refresh(env.phone)
        assert env.phone.sending_paused is True
        resumed = env.client.delete(path, headers=admin)
        assert resumed.status_code == 200 and resumed.json()["sending_paused"] is False

    def test_suspending_an_organization_locks_members_out_until_reactivated(
        self, env: Env, factory: Factory, support: dict[str, str], admin: dict[str, str]
    ) -> None:
        path = f"/api/v1/platform/operations/organizations/{env.organization_id}/status"
        suspend = {"status": "suspended", "reason": "contract ended"}
        assert env.client.get(env.url("/contacts"), headers=env.headers).status_code == 200
        # Read-only platform staff and the organization's own admin cannot change the status.
        assert env.client.put(path, json=suspend, headers=support).status_code == 403
        assert env.client.put(path, json=suspend, headers=env.headers).status_code == 403
        unknown = f"/api/v1/platform/operations/organizations/{uuid4()}/status"
        assert env.client.put(unknown, json=suspend, headers=admin).status_code == 404

        other = factory.organization()
        changed = env.client.put(path, json=suspend, headers=admin)
        assert changed.status_code == 200, changed.text
        assert changed.json()["status"] == "suspended"
        assert env.client.get(env.url("/contacts"), headers=env.headers).status_code == 404
        # Only this organization changed.
        with platform_scope(env.db):
            env.db.refresh(other)
            assert other.status.value == "active"
            entries = env.db.scalars(
                select(AuditEvent).where(
                    AuditEvent.organization_id == env.organization_id,
                    AuditEvent.action == "organization.status_changed",
                )
            ).all()
        assert [entry.summary["reason"] for entry in entries] == ["contract ended"]

        back = env.client.put(path, json={"status": "active", "reason": "renewed"}, headers=admin)
        assert back.status_code == 200 and back.json()["status"] == "active"
        assert env.client.get(env.url("/contacts"), headers=env.headers).status_code == 200

    def test_platform_audit_search_spans_organizations(
        self, env: Env, factory: Factory, support: dict[str, str]
    ) -> None:
        other_org, other_headers = factory.org_with_admin()
        env.client.post(
            org_url(other_org.id, "/teams"), json={"name": "Elsewhere"}, headers=other_headers
        )
        env.client.post(env.url("/teams"), json={"name": "Here"}, headers=env.headers)
        response = env.client.get(
            "/api/v1/platform/audit-events", params={"action": "team.*"}, headers=support
        )
        assert response.status_code == 200, response.text
        orgs = {item["organization_id"] for item in response.json()["items"]}
        assert {str(env.organization_id), str(other_org.id)} <= orgs
        assert (
            env.client.get("/api/v1/platform/audit-events", headers=env.headers).status_code == 403
        )
        export = env.client.get(
            "/api/v1/platform/audit-events/export", params={"action": "team.*"}, headers=support
        )
        assert export.status_code == 200
        assert export.headers["content-type"].startswith("text/csv")
        assert export.text.count("\n") >= 3

    def test_org_audit_export_is_csv_and_audited(self, env: Env) -> None:
        export = env.client.get(env.url("/audit-events/export"), headers=env.headers)
        assert export.status_code == 200, export.text
        assert export.headers["content-type"].startswith("text/csv")
        listed = env.client.get(
            env.url("/audit-events"), params={"action": "audit.exported"}, headers=env.headers
        )
        assert len(listed.json()["items"]) == 1


# --- metrics -------------------------------------------------------------------------------------


class TestMetrics:
    def test_metrics_are_off_without_a_token(self, env: Env) -> None:
        assert env.client.get("/metrics").status_code == 404

    def test_metrics_need_the_token(self, env: Env, app: FastAPI, settings: Settings) -> None:
        token = "metrics-test-token-0123456789"  # gitleaks:allow  # test-only value
        configured = settings.model_copy(update={"metrics_token": SecretStr(token)})
        app.dependency_overrides[get_settings] = lambda: configured
        assert env.client.get("/metrics").status_code == 404
        wrong = env.client.get("/metrics", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 404
        response = env.client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200, response.text
        assert 'cloudcode_outbox_events{status="dead"}' in response.text
        assert "cloudcode_redis_up 1" in response.text
        assert str(env.organization_id) not in response.text


def test_metrics_queue_names_match_the_workers() -> None:
    assert set(CELERY_QUEUES) == {queue.value for queue in QueueName}
