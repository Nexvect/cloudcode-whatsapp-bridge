"""Phase 7: automation rules (API, test panel, engine, safety rules, tenancy)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.outbox.models import OutboxEvent
from app.modules.automation.engine import Engine, RunResult
from app.modules.automation.events import NOTIFICATION_REQUESTED
from app.modules.automation.models import AutomationExecution, AutomationRule
from app.modules.automation.tasks import AUTOMATION_QUEUE, RUN_MESSAGE_RULES
from app.modules.identity.models import OrganizationRole
from app.modules.messaging import MESSAGE_RECEIVED
from app.modules.messaging.models import (
    AutomationState,
    Conversation,
    Message,
    MessageDirection,
    MessageSource,
    ProcessingState,
)
from app.modules.organizations.models import Organization
from app.modules.whatsapp_accounts import CredentialVault
from app.workers.event_routes import EVENT_ROUTES
from app.workers.queues import QueueName
from tests.integration.test_inbox import Inbox
from tests.integration.test_messaging import Env
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration

REPLY = {"type": "reply_text", "text": "Thanks! We reply within the hour."}


# --- helpers -------------------------------------------------------------------------------------


class Auto:
    def __init__(self, env: Env) -> None:
        self.env = env
        self.seen: set[UUID] = set()
        self.counter = 0

    def engine(self, **extra: Any) -> Engine:
        settings = self.env.settings.model_copy(update=extra) if extra else self.env.settings
        return Engine(self.env.db, settings, CredentialVault(get_secret_box()))

    def create(self, expect: int = 201, **body: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": body.pop("name", f"Rule {self.counter}"),
            "trigger": body.pop("trigger", "message_received"),
            "definition": body.pop("definition", {"conditions": [], "actions": [REPLY]}),
            **body,
        }
        self.counter += 1
        response = self.env.client.post(
            self.env.url("/automation/rules"), json=payload, headers=self.env.headers
        )
        assert response.status_code == expect, response.text
        return dict(response.json())

    def says(self, text: str) -> None:
        self.counter += 1
        assert self.env.customer_says(text, wamid=f"wamid.AUTO{self.counter}").status_code == 200
        self.env.process_webhooks()

    def run(self, **settings: Any) -> RunResult:
        """Deliver every new ``message_received`` event to the engine, like the worker does."""
        with platform_scope(self.env.db):
            events = list(
                self.env.db.scalars(
                    select(OutboxEvent)
                    .where(OutboxEvent.event_type == MESSAGE_RECEIVED)
                    .order_by(OutboxEvent.created_at)
                )
            )
        self.env.db.commit()
        total = RunResult()
        for event in events:
            if event.id in self.seen:
                continue
            self.seen.add(event.id)
            result = self.deliver(event.payload)
            total = RunResult(
                total.executed + result.executed,
                total.skipped + result.skipped,
                total.dry_runs + result.dry_runs,
            )
        return total

    def deliver(self, payload: dict[str, Any], **settings: Any) -> RunResult:
        return self.engine(**settings).on_message_received(
            self.env.organization_id,
            conversation_id=UUID(str(payload["conversation_id"])),
            message_id=UUID(str(payload["message_id"])),
            first_message=bool(payload["first_message"]),
            reopened=bool(payload["reopened"]),
        )

    def executions(self) -> list[dict[str, Any]]:
        response = self.env.client.get(
            self.env.url("/automation/executions"), headers=self.env.headers
        )
        assert response.status_code == 200, response.text
        return list(response.json()["items"])

    def automation_replies(self) -> list[Message]:
        bind_tenant(self.env.db, self.env.organization_id)
        rows = list(
            self.env.db.scalars(
                select(Message).where(
                    Message.organization_id == self.env.organization_id,
                    Message.source == MessageSource.AUTOMATION,
                )
            )
        )
        self.env.db.commit()
        return rows

    def conversation(self) -> Conversation:
        bind_tenant(self.env.db, self.env.organization_id)
        return self.env.db.scalars(
            select(Conversation)
            .where(Conversation.organization_id == self.env.organization_id)
            .execution_options(populate_existing=True)
        ).one()


@pytest.fixture
def auto(env: Env) -> Auto:
    return Auto(env)


def keyword(*words: str, actions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "conditions": [{"type": "keywords", "keywords": list(words)}],
        "actions": actions or [REPLY],
    }


# --- rules API -----------------------------------------------------------------------------------


class TestRulesApi:
    def test_create_list_update_delete(self, auto: Auto, env: Env) -> None:
        rule = auto.create(name="Prices", definition=keyword("price"))
        assert rule["status"] == "active"
        assert rule["priority"] == 10
        second = auto.create(name="Fallback")
        assert second["priority"] == 20

        listed = env.client.get(env.url("/automation/rules"), headers=env.headers).json()
        assert [item["id"] for item in listed] == [rule["id"], second["id"]]

        changed = env.client.patch(
            env.url(f"/automation/rules/{rule['id']}"),
            json={"version": rule["version"], "enabled": False},
            headers=env.headers,
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["status"] == "disabled"

        stale = env.client.patch(
            env.url(f"/automation/rules/{rule['id']}"),
            json={"version": rule["version"], "name": "Old copy"},
            headers=env.headers,
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "AUTOMATION_RULE_CHANGED"

        gone = env.client.delete(env.url(f"/automation/rules/{rule['id']}"), headers=env.headers)
        assert gone.status_code == 204
        listed = env.client.get(env.url("/automation/rules"), headers=env.headers).json()
        assert [item["id"] for item in listed] == [second["id"]]

    def test_reorder(self, auto: Auto, env: Env) -> None:
        first, second, third = auto.create(), auto.create(), auto.create()
        order = [third["id"], first["id"], second["id"]]
        response = env.client.put(
            env.url("/automation/rules/order"), json={"rule_ids": order}, headers=env.headers
        )
        assert response.status_code == 200, response.text
        assert [item["id"] for item in response.json()] == order
        partial = env.client.put(
            env.url("/automation/rules/order"), json={"rule_ids": order[:2]}, headers=env.headers
        )
        assert partial.status_code == 422

    @pytest.mark.parametrize(
        ("body", "reason"),
        [
            ({"trigger": "no_reply"}, "no_reply_minutes_mismatch"),
            ({"trigger": "message_received", "no_reply_minutes": 30}, "no_reply_minutes_mismatch"),
            (
                {
                    "trigger": "no_reply",
                    "no_reply_minutes": 30,
                    "definition": keyword("price"),
                },
                "condition_needs_message",
            ),
            (
                {"definition": {"actions": [{"type": "assign_team", "team_id": str(uuid4())}]}},
                "team_not_found",
            ),
            (
                {"definition": {"actions": [{"type": "add_tags", "tag_ids": [str(uuid4())]}]}},
                "tag_not_found",
            ),
            ({"phone_number_ids": [str(uuid4())]}, "phone_number_not_found"),
        ],
    )
    def test_invalid_rules_are_refused(self, auto: Auto, body: dict[str, Any], reason: str) -> None:
        error = auto.create(expect=422, **body)
        assert error["error"]["details"]["reason"] == reason

    def test_unsafe_definition_is_refused(self, auto: Auto) -> None:
        too_many = {"actions": [{"type": "add_note", "text": "x"}] * 6}
        auto.create(expect=422, definition=too_many)
        auto.create(expect=422, definition={"conditions": [{"type": "regex", "pattern": "("}]})

    def test_agents_read_but_do_not_change(self, auto: Auto, env: Env, factory: Factory) -> None:
        rule = auto.create()
        agent = factory.member(_org(env), OrganizationRole.AGENT)
        headers = factory.login(agent)
        assert env.client.get(env.url("/automation/rules"), headers=headers).status_code == 200
        response = env.client.patch(
            env.url(f"/automation/rules/{rule['id']}"),
            json={"version": rule["version"], "enabled": False},
            headers=headers,
        )
        assert response.status_code == 403

    def test_audit_never_holds_reply_text(self, auto: Auto, env: Env) -> None:
        auto.create(definition={"actions": [{"type": "reply_text", "text": "secret words"}]})
        response = env.client.get(env.url("/audit-events"), headers=env.headers)
        assert response.status_code == 200, response.text
        assert "secret words" not in response.text
        assert "automation.rule_created" in response.text


def _org(env: Env) -> Any:
    with platform_scope(env.db):
        organization = env.db.get(Organization, env.organization_id)
    assert organization is not None
    return organization


# --- dry-run test panel --------------------------------------------------------------------------


class TestPanel:
    def test_first_match_wins_and_dry_runs_are_listed(self, auto: Auto, env: Env) -> None:
        shadow = auto.create(name="Shadow", dry_run=True, definition=keyword("price"))
        prices = auto.create(name="Prices", definition=keyword("price"))
        auto.create(name="Fallback")
        response = env.client.post(
            env.url("/automation/test"), json={"text": "what's the price?"}, headers=env.headers
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["matched_rule_id"] == prices["id"]
        assert result["dry_run_rule_ids"] == [shadow["id"]]
        assert result["actions"] == [REPLY]
        assert "cooldown" in " ".join(result["not_checked"])

    def test_no_match_keeps_default_routing(self, auto: Auto, env: Env) -> None:
        auto.create(definition=keyword("price"))
        result = env.client.post(
            env.url("/automation/test"), json={"text": "hello"}, headers=env.headers
        ).json()
        assert result["matched_rule_id"] is None

    def test_panel_changes_nothing(self, auto: Auto, env: Env) -> None:
        auto.create()
        env.client.post(env.url("/automation/test"), json={"text": "hi"}, headers=env.headers)
        assert auto.executions() == []
        assert auto.automation_replies() == []


# --- the engine ----------------------------------------------------------------------------------


class TestEngine:
    def test_message_route_is_registered(self) -> None:
        routes = EVENT_ROUTES[MESSAGE_RECEIVED]
        assert [(route.task_name, route.queue) for route in routes] == [
            (RUN_MESSAGE_RULES, QueueName.AUTOMATION)
        ]
        assert QueueName.AUTOMATION.value == AUTOMATION_QUEUE

    def test_first_match_replies_once(self, auto: Auto) -> None:
        auto.create(name="Prices", definition=keyword("price"))
        auto.create(name="Fallback")
        auto.says("what's the price?")
        assert auto.run() == RunResult(executed=1)
        [execution] = auto.executions()
        assert execution["status"] == "succeeded"
        assert execution["rule_name"] == "Prices"
        [action] = execution["actions"]
        assert action["outcome"] == "succeeded"
        [reply] = auto.automation_replies()
        assert reply.processing_state is ProcessingState.QUEUED
        assert reply.content["body"] == REPLY["text"]

    def test_redelivery_does_nothing(self, auto: Auto) -> None:
        auto.create()
        auto.says("hello")
        auto.run()
        with platform_scope(auto.env.db):
            event = auto.env.db.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == MESSAGE_RECEIVED)
            ).one()
        auto.env.db.commit()
        assert auto.deliver(event.payload) == RunResult()
        assert len(auto.executions()) == 1
        assert len(auto.automation_replies()) == 1

    def test_no_match_records_nothing(self, auto: Auto) -> None:
        auto.create(definition=keyword("price"))
        auto.says("hello")
        assert auto.run() == RunResult()
        assert auto.executions() == []

    def test_opened_and_reopened_triggers(self, auto: Auto, env: Env) -> None:
        auto.create(name="Welcome", trigger="conversation_opened")
        auto.says("hi")
        auto.says("hi again")
        assert auto.run() == RunResult(executed=1)  # only the first message opens it

    def test_manual_takeover_skips(self, auto: Auto, env: Env) -> None:
        auto.create()
        auto.says("hello")
        conversation_id = env.conversation_id()
        taken = env.client.post(
            env.url(f"/conversations/{conversation_id}/takeover"), headers=env.headers
        )
        assert taken.status_code == 200, taken.text
        assert auto.conversation().automation_state is AutomationState.PAUSED_FOR_MANUAL
        assert auto.run() == RunResult(skipped=1)
        [execution] = auto.executions()
        assert execution["status"] == "skipped"
        assert execution["skip_reason"] == "manual_takeover"
        assert auto.automation_replies() == []

    def test_cooldown(self, auto: Auto) -> None:
        auto.create(cooldown_seconds=600)
        auto.says("one")
        auto.says("two")
        assert auto.run() == RunResult(executed=1, skipped=1)
        reasons = [item["skip_reason"] for item in auto.executions()]
        assert "cooldown" in reasons
        assert len(auto.automation_replies()) == 1

    def test_hourly_limit(self, auto: Auto, env: Env) -> None:
        auto.create(cooldown_seconds=0)
        auto.says("one")
        auto.says("two")
        auto.says("three")
        with platform_scope(env.db):
            events = list(
                env.db.scalars(
                    select(OutboxEvent)
                    .where(OutboxEvent.event_type == MESSAGE_RECEIVED)
                    .order_by(OutboxEvent.created_at)
                )
            )
        env.db.commit()
        results = [
            auto.deliver(event.payload, automation_max_runs_per_conversation_hour=2)
            for event in events
        ]
        assert results[-1] == RunResult(skipped=1)
        newest = auto.executions()[0]
        assert newest["skip_reason"] == "conversation_hourly_limit"

    def test_dry_run_records_and_does_not_stop_the_next_rule(self, auto: Auto) -> None:
        auto.create(name="Shadow", dry_run=True, definition=keyword("price"))
        auto.create(name="Live", definition=keyword("price"))
        auto.says("price?")
        assert auto.run() == RunResult(executed=1, dry_runs=1)
        statuses = sorted(item["status"] for item in auto.executions())
        assert statuses == ["dry_run", "succeeded"]
        assert len(auto.automation_replies()) == 1

    def test_one_failed_action_does_not_undo_the_others(self, auto: Auto, env: Env) -> None:
        template = {"type": "reply_template", "template_id": str(uuid4())}  # not ours
        note = {"type": "notify", "message": "VIP wrote", "user_ids": [], "team_ids": []}
        members = env.client.get(env.url("/users"), headers=env.headers).json()["items"]
        user_id = members[0]["user_id"]
        note["user_ids"] = [user_id]
        rule = auto.create(definition={"actions": [note]})
        # The template is checked on save, so put the unusable reply in afterwards.
        bind_tenant(env.db, env.organization_id)
        env.db.execute(
            update(AutomationRule)
            .where(AutomationRule.id == UUID(rule["id"]))
            .values(definition={"schema_version": 1, "conditions": [], "actions": [template, note]})
        )
        env.db.commit()
        auto.says("hello")
        auto.run()
        [execution] = auto.executions()
        assert execution["status"] == "partially_failed"
        outcomes = [(item["action_type"], item["outcome"]) for item in execution["actions"]]
        assert outcomes == [("reply_template", "failed"), ("notify", "succeeded")]
        with platform_scope(env.db):
            notified = env.db.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == NOTIFICATION_REQUESTED)
            )
        assert notified == 1

    def test_own_messages_never_trigger(self, auto: Auto, env: Env) -> None:
        auto.create(cooldown_seconds=0)
        auto.says("hello")
        auto.run()
        # The automation reply is ours: delivering it again as an event must do nothing.
        [reply] = auto.automation_replies()
        result = auto.deliver(
            {
                "conversation_id": reply.conversation_id,
                "message_id": reply.id,
                "first_message": False,
                "reopened": False,
            }
        )
        assert result == RunResult()


# --- routing actions (the Phase 6 inbox) ---------------------------------------------------------


class TestInboxActions:
    def test_assign_team_person_and_note(self, auto: Auto, inbox: Inbox) -> None:
        agent, _ = inbox.person(OrganizationRole.AGENT, team=inbox.sales)
        auto.create(
            definition=keyword(
                "invoice",
                actions=[
                    {"type": "assign_team", "team_id": inbox.sales},
                    {"type": "assign_user", "user_id": str(agent.id)},
                    {"type": "add_note", "text": "Billing question, routed by rule"},
                ],
            )
        )
        conversation_id = inbox.customer_writes("about my invoice", wamid="wamid.INV1")
        assert auto.run() == RunResult(executed=1)
        conversation = inbox.get(conversation_id, inbox.admin).json()
        assert conversation["team_id"] == inbox.sales
        assert conversation["assignee_user_id"] == str(agent.id)
        events = inbox.events(conversation_id)
        by_rule = [item for item in events if item["reason"] == "automation_rule"]
        assert [item["event_type"] for item in by_rule] == ["team_changed", "assigned"]
        assert all(item["actor_type"] == "system" for item in by_rule)
        notes = inbox.client.get(
            inbox.url(f"/conversations/{conversation_id}/notes"), headers=inbox.admin
        ).json()["items"]
        assert [note["body"] for note in notes] == ["Billing question, routed by rule"]

    def test_assignee_outside_the_team_fails_alone(self, auto: Auto, inbox: Inbox) -> None:
        outsider, _ = inbox.person(OrganizationRole.AGENT, team=inbox.sales)
        auto.create(
            definition={
                "actions": [
                    {"type": "assign_user", "user_id": str(outsider.id)},  # not in Support
                    {"type": "add_note", "text": "seen by rule"},
                ]
            }
        )
        conversation_id = inbox.customer_writes("hello", wamid="wamid.INV2")
        auto.run()
        [execution] = auto.executions()
        assert execution["status"] == "partially_failed"
        assert execution["actions"][0]["error_code"] == "not_in_team"
        assert inbox.get(conversation_id, inbox.admin).json()["assignee_user_id"] is None


# --- "no reply" ----------------------------------------------------------------------------------


class TestNoReply:
    def wait(self, env: Env, minutes: int) -> None:
        """Pretend the customer's last message came ``minutes`` ago."""
        bind_tenant(env.db, env.organization_id)
        earlier = utcnow() - timedelta(minutes=minutes)
        env.db.execute(
            update(Conversation)
            .where(Conversation.organization_id == env.organization_id)
            .values(last_inbound_at=earlier)
        )
        env.db.execute(
            update(Message)
            .where(
                Message.organization_id == env.organization_id,
                Message.direction == MessageDirection.INBOUND,
            )
            .values(occurred_at=earlier)
        )
        env.db.commit()

    def test_fires_once_per_waiting_period(self, auto: Auto, env: Env) -> None:
        auto.create(trigger="no_reply", no_reply_minutes=30)
        auto.says("anyone there?")
        assert auto.engine().check_no_reply() == RunResult()  # not waited long enough
        self.wait(env, 31)
        assert auto.engine().check_no_reply() == RunResult(executed=1)
        assert auto.engine().check_no_reply() == RunResult()  # answered now (queued reply)

    def test_failed_reply_does_not_count_as_answer(self, auto: Auto, env: Env) -> None:
        auto.create(trigger="no_reply", no_reply_minutes=30, cooldown_seconds=0)
        auto.says("anyone there?")
        self.wait(env, 31)
        assert auto.engine().check_no_reply() == RunResult(executed=1)
        bind_tenant(env.db, env.organization_id)
        env.db.execute(
            update(Message)
            .where(Message.source == MessageSource.AUTOMATION)
            .values(processing_state=ProcessingState.REJECTED)
        )
        env.db.commit()
        # Still unanswered, but this waiting period already had its run.
        assert auto.engine().check_no_reply() == RunResult()
        with platform_scope(env.db):
            runs = env.db.scalar(select(func.count()).select_from(AutomationExecution))
        assert runs == 1

    def test_agent_reply_stops_it(self, auto: Auto, env: Env) -> None:
        auto.create(trigger="no_reply", no_reply_minutes=30)
        conversation_id = env.open_conversation()
        assert env.reply(conversation_id, {"type": "text", "text": "On it"}).status_code == 202
        self.wait(env, 31)
        # The agent's reply is newer than the customer's message only if it was sent after it.
        bind_tenant(env.db, env.organization_id)
        env.db.execute(
            update(Message)
            .where(Message.direction == MessageDirection.OUTBOUND)
            .values(created_at=utcnow())
        )
        env.db.commit()
        assert auto.engine().check_no_reply() == RunResult()


# --- tenancy -------------------------------------------------------------------------------------


class TestTenancy:
    def test_other_organizations_cannot_see_rules_or_runs(
        self, auto: Auto, env: Env, factory: Factory, client: TestClient
    ) -> None:
        rule = auto.create()
        auto.says("hello")
        auto.run()
        [execution] = auto.executions()
        other, headers = factory.org_with_admin()
        env.db.commit()
        mine = env.organization_id
        for path in (
            f"/automation/rules/{rule['id']}",
            f"/automation/executions/{execution['id']}",
        ):
            # Their own organization's URL: the object is simply not there.
            assert client.get(org_url(other.id, path), headers=headers).status_code == 404
            # Our organization's URL: they are not a member.
            assert client.get(org_url(mine, path), headers=headers).status_code in (403, 404)
        listed = client.get(org_url(other.id, "/automation/rules"), headers=headers).json()
        assert listed == []
        runs = client.get(org_url(other.id, "/automation/executions"), headers=headers).json()
        assert runs["items"] == []

    def test_rls_hides_rows_from_another_tenant(
        self, auto: Auto, env: Env, factory: Factory
    ) -> None:
        auto.create()
        other = factory.organization()
        env.db.commit()
        bind_tenant(env.db, other.id)
        assert env.db.scalar(select(func.count()).select_from(AutomationRule)) == 0
        env.db.rollback()
