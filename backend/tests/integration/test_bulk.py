"""Phase 8: bulk messaging (jobs, versions, preview, runs, the runner, safety, tenancy)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select, text, update

from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.audit import AuditEvent
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.outbox.models import OutboxEvent
from app.modules.bulk import RUN_AUTO_PAUSED, RUN_CREATED
from app.modules.bulk.models import BulkRunRecipient, RecipientState
from app.modules.bulk.runner import Runner
from app.modules.bulk.tasks import BULK_QUEUE, PREPARE_RUN_CREATED
from app.modules.contacts.models import Contact, ContactPhoneNumber, ContactStatus
from app.modules.identity.models import OrganizationRole
from app.modules.messaging.models import Message, MessageSource
from app.modules.whatsapp_accounts import CredentialVault
from app.modules.whatsapp_accounts.models import MetaTemplate
from app.workers.event_routes import EVENT_ROUTES
from app.workers.queues import QueueName
from tests.integration.test_automation import _org
from tests.integration.test_messaging import Env
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration

NAME_VARIABLE = {"source": "contact_name", "fallback": "there"}


class Bulk:
    """Helpers for the bulk API, the runner and the fake Meta on top of ``Env``."""

    def __init__(self, env: Env) -> None:
        self.env = env
        self.counter = 0

    # --- contacts ------------------------------------------------------------------------------

    def contact(
        self,
        name: str | None,
        number: str | None,
        opt_in_status: str = "opted_in",
        extra: dict[str, Any] | None = None,
    ) -> str:
        body: dict[str, Any] = {"display_name": name, "phones": [], **(extra or {})}
        if number:
            body["phones"] = [{"number": number, "opt_in_status": opt_in_status}]
        response = self.env.client.post(
            self.env.url("/contacts"), json=body, headers=self.env.headers
        )
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    def tag(self, name: str) -> str:
        response = self.env.client.post(
            self.env.url("/contact-tags"), json={"name": name}, headers=self.env.headers
        )
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    # --- jobs ----------------------------------------------------------------------------------

    def definition(self, **overrides: Any) -> dict[str, Any]:
        return {
            "phone_number_id": str(self.env.phone.id),
            "template_id": self.env.template_id("order_update"),
            "variables": [NAME_VARIABLE],
            "audience": {"all_contacts": True},
            **overrides,
        }

    def create_job(self, expect: int = 201, **definition: Any) -> dict[str, Any]:
        self.counter += 1
        response = self.env.client.post(
            self.env.url("/bulk/jobs"),
            json={"name": f"Campaign {self.counter}", "definition": self.definition(**definition)},
            headers=self.env.headers,
        )
        assert response.status_code == expect, response.text
        return dict(response.json())

    def activate(self, job: dict[str, Any]) -> dict[str, Any]:
        response = self.env.client.post(
            self.env.url(f"/bulk/jobs/{job['id']}/activate"),
            json={"revision": job["revision"]},
            headers=self.env.headers,
        )
        assert response.status_code == 200, response.text
        return dict(response.json())

    def active_job(self, **definition: Any) -> dict[str, Any]:
        return self.activate(self.create_job(**definition))

    def start(
        self, job: dict[str, Any], expect: int = 202, key: str | None = None, **body: Any
    ) -> dict[str, Any]:
        headers = dict(self.env.headers)
        if key:
            headers["Idempotency-Key"] = key
        response = self.env.client.post(
            self.env.url(f"/bulk/jobs/{job['id']}/runs"),
            json={"expected_version": job["latest_version"], **body},
            headers=headers,
        )
        assert response.status_code == expect, response.text
        return dict(response.json())

    def get_run(self, run_id: str) -> dict[str, Any]:
        response = self.env.client.get(
            self.env.url(f"/bulk/runs/{run_id}"), headers=self.env.headers
        )
        assert response.status_code == 200, response.text
        return dict(response.json())

    def control(self, run_id: str, action: str, expect: int = 200) -> dict[str, Any]:
        response = self.env.client.post(
            self.env.url(f"/bulk/runs/{run_id}/{action}"), headers=self.env.headers
        )
        assert response.status_code == expect, response.text
        return dict(response.json())

    # --- workers -------------------------------------------------------------------------------

    def runner(self, **settings: Any) -> Runner:
        merged = self.env.settings.model_copy(update=settings) if settings else self.env.settings
        return Runner(self.env.db, merged, CredentialVault(get_secret_box()))

    def prepare(self, run_id: str) -> None:
        self.runner().prepare(self.env.organization_id, UUID(run_id))

    def batch(self, run_id: str, **settings: Any) -> Any:
        return self.runner(**settings).process_batch(self.env.organization_id, UUID(run_id))

    def deliver_all(self) -> None:
        """Play the outbound worker for every queued bulk message."""
        bind_tenant(self.env.db, self.env.organization_id)
        ids = list(
            self.env.db.scalars(
                select(Message.id).where(
                    Message.organization_id == self.env.organization_id,
                    Message.source == MessageSource.BULK_JOB,
                )
            )
        )
        self.env.db.commit()
        for message_id in ids:
            self.env.deliver(message_id)

    def bulk_messages(self) -> int:
        bind_tenant(self.env.db, self.env.organization_id)
        count = self.env.db.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.source == MessageSource.BULK_JOB)
        )
        return int(count or 0)

    def run_to_end(self, run_id: str) -> dict[str, Any]:
        self.prepare(run_id)
        for _ in range(20):
            self.batch(run_id)
            self.deliver_all()
            run = self.get_run(run_id)
            if run["status"] in {"completed", "cancelled", "failed", "paused"}:
                return run
        raise AssertionError("run did not finish")

    def recipients(self, run_id: str, **params: Any) -> list[dict[str, Any]]:
        response = self.env.client.get(
            self.env.url(f"/bulk/runs/{run_id}/recipients"), params=params, headers=self.env.headers
        )
        assert response.status_code == 200, response.text
        return list(response.json()["items"])


@pytest.fixture
def bulk(env: Env) -> Bulk:
    return Bulk(env)


# --- jobs and versions ---------------------------------------------------------------------------


class TestJobs:
    def test_create_edit_version_activate_clone_archive(self, bulk: Bulk, env: Env) -> None:
        job = bulk.create_job()
        assert job["status"] == "draft"
        assert job["latest_version"] == 1

        changed = env.client.patch(
            env.url(f"/bulk/jobs/{job['id']}"),
            json={
                "revision": job["revision"],
                "definition": bulk.definition(variables=[{"source": "text", "value": "friend"}]),
            },
            headers=env.headers,
        )
        assert changed.status_code == 200, changed.text
        job = changed.json()
        assert job["latest_version"] == 2
        stale = env.client.patch(
            env.url(f"/bulk/jobs/{job['id']}"),
            json={"revision": 1, "name": "Old copy"},
            headers=env.headers,
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "BULK_JOB_CHANGED"

        versions = env.client.get(env.url(f"/bulk/jobs/{job['id']}/versions"), headers=env.headers)
        assert [v["number"] for v in versions.json()] == [2, 1]
        assert versions.json()[1]["definition"]["variables"] == [NAME_VARIABLE]

        job = bulk.activate(job)
        assert job["status"] == "active"

        clone = env.client.post(
            env.url(f"/bulk/jobs/{job['id']}/clone"), json={}, headers=env.headers
        ).json()
        assert clone["name"] == f"Copy of {job['name']}"
        assert clone["status"] == "draft"
        assert clone["cloned_from_job_id"] == job["id"]
        assert clone["definition"] == job["definition"]

        assert (
            env.client.delete(env.url(f"/bulk/jobs/{job['id']}"), headers=env.headers).status_code
            == 204
        )
        listed = env.client.get(env.url("/bulk/jobs"), headers=env.headers).json()
        assert [j["id"] for j in listed] == [clone["id"]]
        archived = env.client.post(
            env.url(f"/bulk/jobs/{job['id']}/runs"),
            json={"expected_version": 2},
            headers=env.headers,
        )
        assert archived.status_code == 409
        assert archived.json()["error"]["code"] == "BULK_JOB_ARCHIVED"

    def test_settings_must_point_at_this_organization(self, bulk: Bulk, factory: Factory) -> None:
        other = factory.organization()
        bulk.create_job(expect=422, audience={"tag_ids": [str(other.id)]})
        bulk.create_job(expect=422, template_id=str(other.id))
        bulk.create_job(expect=422, audience={})  # picks nobody
        bulk.create_job(
            expect=422, variables=[{"source": "custom_field", "key": "nope", "fallback": "x"}]
        )

    def test_activation_needs_a_sendable_template_and_matching_variables(
        self, bulk: Bulk, env: Env
    ) -> None:
        job = bulk.create_job(variables=[])
        refused = env.client.post(
            env.url(f"/bulk/jobs/{job['id']}/activate"),
            json={"revision": job["revision"]},
            headers=env.headers,
        )
        assert refused.status_code == 422
        assert refused.json()["error"]["details"]["reason"] == "variable_count_mismatch"
        pending = bulk.create_job(template_id=env.template_id("new_arrivals"))
        refused = env.client.post(
            env.url(f"/bulk/jobs/{pending['id']}/activate"),
            json={"revision": pending["revision"]},
            headers=env.headers,
        )
        assert refused.json()["error"]["details"]["reason"] == "template_not_approved"

    def test_draft_jobs_cannot_run(self, bulk: Bulk) -> None:
        job = bulk.create_job()
        bulk.start(job, expect=409)


# --- eligibility preview -------------------------------------------------------------------------


class TestPreview:
    def test_preview_counts_and_explains_exclusions(self, bulk: Bulk, env: Env) -> None:
        skip = bulk.tag("Do not contact")
        bulk.contact("Opted In", "+923001110001")
        bulk.contact(None, "+923001110002")  # no name: the fallback is used
        bulk.contact("Opted Out", "+923001110003", opt_in_status="opted_out")
        bulk.contact("Unknown", "+923001110004", opt_in_status="unknown")
        bulk.contact("No Phone", None)
        bulk.contact("Tagged", "+923001110005", extra={"tag_ids": [skip]})
        suppressed = bulk.contact("Suppressed", "+923001110006")
        bind_tenant(env.db, env.organization_id)
        env.db.execute(
            update(ContactPhoneNumber)
            .where(ContactPhoneNumber.contact_id == UUID(suppressed))
            .values(suppressed_at=utcnow())
        )
        env.db.commit()

        response = env.client.post(
            env.url("/bulk/preview"),
            json={
                "definition": bulk.definition(
                    audience={"all_contacts": True, "exclude_tag_ids": [skip]}
                )
            },
            headers=env.headers,
        )
        assert response.status_code == 200, response.text
        preview = response.json()
        assert preview["eligible"] == 2
        assert preview["excluded"] == {
            "excluded_tag": 1,
            "no_phone": 1,
            "not_opted_in": 1,
            "opted_out": 1,
            "suppressed": 1,
        }
        assert preview["template_problem"] is None
        assert {tuple(s["body_parameters"]) for s in preview["sample"]} == {
            ("Opted In",),
            ("there",),
        }

        allow_unknown = env.client.post(
            env.url("/bulk/preview"),
            json={"definition": bulk.definition(opt_in_policy="allow_unknown")},
            headers=env.headers,
        ).json()
        assert allow_unknown["eligible"] == 4  # opted in, unnamed, unknown, tagged
        assert "opted_out" in allow_unknown["excluded"]

    def test_missing_variable_and_unavailable_contacts(self, bulk: Bulk, env: Env) -> None:
        response = env.client.post(
            env.url("/contact-fields"),
            json={"key": "city", "label": "City", "field_type": "text"},
            headers=env.headers,
        )
        assert response.status_code == 201, response.text
        has_city = bulk.contact(
            "Has City", "+923002220001", extra={"custom_fields": {"city": "Lahore"}}
        )
        no_city = bulk.contact("No City", "+923002220002")
        gone = bulk.contact("Gone", "+923002220003")
        bind_tenant(env.db, env.organization_id)
        env.db.execute(
            update(Contact).where(Contact.id == UUID(gone)).values(status=ContactStatus.ARCHIVED)
        )
        env.db.commit()
        preview = env.client.post(
            env.url("/bulk/preview"),
            json={
                "definition": bulk.definition(
                    variables=[{"source": "custom_field", "key": "city"}],
                    audience={"contact_ids": [has_city, no_city, gone]},
                )
            },
            headers=env.headers,
        ).json()
        assert preview["eligible"] == 1
        assert preview["excluded"] == {"contact_unavailable": 1, "missing_variable": 1}
        assert preview["sample"][0]["body_parameters"] == ["Lahore"]


# --- runs ----------------------------------------------------------------------------------------


class TestRuns:
    def test_run_sends_once_to_each_eligible_number(self, bulk: Bulk, env: Env) -> None:
        for n in range(3):
            bulk.contact(f"Customer {n}", f"+92300333000{n}")
        bulk.contact("Opted Out", "+923003330009", opt_in_status="opted_out")
        job = bulk.active_job()
        run = bulk.start(job, key="start-run-1")
        assert run["status"] == "preparing"
        replay = env.client.post(
            env.url(f"/bulk/jobs/{job['id']}/runs"),
            json={"expected_version": 1},
            headers={**env.headers, "Idempotency-Key": "start-run-1"},
        )
        assert replay.status_code == 200
        assert replay.headers["Idempotent-Replayed"] == "true"
        assert replay.json()["id"] == run["id"]
        bulk.start(job, expect=409)  # one unfinished run per job

        finished = bulk.run_to_end(run["id"])
        assert finished["status"] == "completed"
        assert finished["eligible_recipients"] == 3
        assert finished["exclusion_counts"] == {"opted_out": 1}
        assert finished["progress"]["submitted"] == 3
        assert finished["progress"]["excluded"] == 1
        assert finished["template_body"] == "Hello {{1}}, this is order_update."
        assert len(env.fake.sent_messages) == 3
        assert sorted(m["to"] for m in env.fake.sent_messages) == [
            "923003330000",
            "923003330001",
            "923003330002",
        ]

        # Workers running again (a retried task, a duplicated beat) change nothing.
        bulk.prepare(run["id"])
        bulk.batch(run["id"])
        bulk.deliver_all()
        assert len(env.fake.sent_messages) == 3
        assert bulk.bulk_messages() == 3

        events = env.client.get(env.url(f"/bulk/runs/{run['id']}/events"), headers=env.headers)
        assert [e["event_type"] for e in events.json()] == [
            "created",
            "prepared",
            "started",
            "completed",
        ]
        outbox = env.db.scalars(
            select(OutboxEvent.event_type).where(OutboxEvent.event_type == RUN_CREATED)
        ).all()
        assert len(outbox) == 1

    def test_a_lost_commit_never_sends_twice(self, bulk: Bulk, env: Env) -> None:
        """If a recipient looks pending again after its message was queued (a worker died
        between the two), the correlation key finds the message instead of queueing another."""
        bulk.contact("Customer", "+923004440001")
        run = bulk.start(bulk.active_job())
        bulk.prepare(run["id"])
        bulk.batch(run["id"])
        bind_tenant(env.db, env.organization_id)
        env.db.execute(
            update(BulkRunRecipient)
            .where(BulkRunRecipient.run_id == UUID(run["id"]))
            .values(state=RecipientState.PENDING, message_id=None, submitted_at=None)
        )
        env.db.commit()
        bulk.batch(run["id"])
        assert bulk.bulk_messages() == 1
        bulk.deliver_all()
        bulk.batch(run["id"])
        assert len(env.fake.sent_messages) == 1
        assert bulk.get_run(run["id"])["status"] == "completed"

    def test_editing_the_job_never_changes_a_past_run(self, bulk: Bulk, env: Env) -> None:
        bulk.contact("Customer", "+923005550001")
        job = bulk.active_job()
        first = bulk.start(job)
        bulk.run_to_end(first["id"])

        edited = env.client.patch(
            env.url(f"/bulk/jobs/{job['id']}"),
            json={
                "revision": job["revision"],
                "definition": bulk.definition(variables=[{"source": "text", "value": "VIP"}]),
            },
            headers=env.headers,
        ).json()
        assert edited["latest_version"] == 2
        stale = env.client.post(
            env.url(f"/bulk/jobs/{job['id']}/runs"),
            json={"expected_version": 1},
            headers=env.headers,
        )
        assert stale.status_code == 409  # the previewed version is no longer the latest
        second = bulk.start(edited)
        bulk.run_to_end(second["id"])

        past = bulk.get_run(first["id"])
        assert past["job_version"] == 1
        assert bulk.recipients(first["id"])[0]["state"] == "submitted"
        assert bulk.get_run(second["id"])["job_version"] == 2
        sent = [
            m["template"]["components"][0]["parameters"][0]["text"] for m in env.fake.sent_messages
        ]
        assert sent == ["Customer", "VIP"]
        history = env.client.get(
            env.url("/bulk/runs"), params={"job_id": job["id"]}, headers=env.headers
        ).json()
        assert [r["number"] for r in history["items"]] == [2, 1]

    def test_pause_resume_and_cancel_between_batches(self, bulk: Bulk, env: Env) -> None:
        for n in range(4):
            bulk.contact(f"Customer {n}", f"+92300666000{n}")
        run = bulk.start(bulk.active_job())
        bulk.prepare(run["id"])
        bulk.batch(run["id"], bulk_batch_size=1)
        assert bulk.control(run["id"], "pause")["status"] == "pause_requested"
        bulk.batch(run["id"], bulk_batch_size=1)
        assert bulk.get_run(run["id"])["status"] == "paused"
        bulk.batch(run["id"], bulk_batch_size=1)
        assert bulk.bulk_messages() == 1  # nothing sent while paused

        assert bulk.control(run["id"], "resume")["status"] == "running"
        bulk.batch(run["id"], bulk_batch_size=1)
        assert bulk.bulk_messages() == 2

        assert bulk.control(run["id"], "cancel")["status"] == "cancel_requested"
        bulk.batch(run["id"], bulk_batch_size=1)
        cancelled = bulk.get_run(run["id"])
        assert cancelled["status"] == "cancelled"
        assert cancelled["progress"]["cancelled"] == 2
        assert bulk.bulk_messages() == 2
        bulk.control(run["id"], "resume", expect=409)

    def test_quality_drop_pauses_with_an_alert(self, bulk: Bulk, env: Env) -> None:
        for n in range(2):
            bulk.contact(f"Customer {n}", f"+92300777000{n}")
        env.phone.quality_rating = "GREEN"
        env.db.commit()
        run = bulk.start(bulk.active_job())
        bulk.prepare(run["id"])
        bulk.batch(run["id"], bulk_batch_size=1)
        env.phone.quality_rating = "YELLOW"
        env.db.commit()
        bulk.batch(run["id"], bulk_batch_size=1)
        paused = bulk.get_run(run["id"])
        assert paused["status"] == "paused"
        assert paused["status_reason"] == "quality_dropped"
        assert bulk.bulk_messages() == 1
        with platform_scope(env.db):
            alerts = env.db.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == RUN_AUTO_PAUSED)
            ).all()
            audit = env.db.scalars(
                select(AuditEvent.action).where(AuditEvent.action == "bulk.run_auto_paused")
            ).all()
        assert len(alerts) == 1
        assert audit == ["bulk.run_auto_paused"]

        resumed = bulk.control(run["id"], "resume")
        assert resumed["quality_baseline"] == "YELLOW"
        bulk.batch(run["id"], bulk_batch_size=1)
        assert bulk.bulk_messages() == 2

    def test_red_sender_cannot_start(self, bulk: Bulk, env: Env) -> None:
        bulk.contact("Customer", "+923008880001")
        job = bulk.active_job()
        env.phone.quality_rating = "RED"
        env.db.commit()
        response = env.client.post(
            env.url(f"/bulk/jobs/{job['id']}/runs"),
            json={"expected_version": 1},
            headers=env.headers,
        )
        assert response.status_code == 409
        assert response.json()["error"]["details"]["reason"] == "sender_quality_low"

    def test_template_change_pauses_and_blocks_resume(self, bulk: Bulk, env: Env) -> None:
        bulk.contact("Customer", "+923009990001")
        run = bulk.start(bulk.active_job())
        bulk.prepare(run["id"])
        bind_tenant(env.db, env.organization_id)
        env.db.execute(
            update(MetaTemplate)
            .where(MetaTemplate.id == UUID(env.template_id("order_update")))
            .values(content_hash="changed-in-meta")
        )
        env.db.commit()
        bulk.batch(run["id"])
        assert bulk.get_run(run["id"])["status_reason"] == "template_changed"
        refused = env.client.post(env.url(f"/bulk/runs/{run['id']}/resume"), headers=env.headers)
        assert refused.status_code == 409
        assert refused.json()["error"]["details"]["reason"] == "template_changed"
        assert bulk.bulk_messages() == 0

    def test_number_pause_holds_without_failing_anyone(self, bulk: Bulk, env: Env) -> None:
        bulk.contact("Customer", "+923001010101")
        run = bulk.start(bulk.active_job())
        bulk.prepare(run["id"])
        env.phone.sending_paused = True
        env.db.commit()
        result = bulk.batch(run["id"])
        assert result.held == "number_paused"
        held = bulk.get_run(run["id"])
        assert held["status"] == "running"
        assert held["status_reason"] == "held:number_paused"
        assert held["progress"]["pending"] == 1
        env.phone.sending_paused = False
        env.db.commit()
        assert bulk.run_to_end(run["id"])["status"] == "completed"
        assert len(env.fake.sent_messages) == 1

    def test_scheduled_run_waits_for_its_time(self, bulk: Bulk, env: Env) -> None:
        bulk.contact("Customer", "+923001212121")
        later = (utcnow() + timedelta(hours=1)).isoformat()
        run = bulk.start(bulk.active_job(), scheduled_at=later)
        bulk.prepare(run["id"])
        bulk.batch(run["id"])
        assert bulk.get_run(run["id"])["status"] == "queued"
        assert UUID(run["id"]) not in {d.run_id for d in bulk.runner().due_runs()}
        assert bulk.bulk_messages() == 0
        too_far = (utcnow() + timedelta(days=60)).isoformat()
        bulk.control(run["id"], "cancel")
        response = env.client.post(
            env.url(f"/bulk/jobs/{run['job_id']}/runs"),
            json={"expected_version": 1, "scheduled_at": too_far},
            headers=env.headers,
        )
        assert response.json()["error"]["details"]["reason"] == "scheduled_too_far_ahead"

    def test_nobody_eligible_completes_at_once(self, bulk: Bulk, env: Env) -> None:
        bulk.contact("Opted Out", "+923001313131", opt_in_status="opted_out")
        run = bulk.start(bulk.active_job())
        bulk.prepare(run["id"])
        done = bulk.get_run(run["id"])
        assert done["status"] == "completed"
        assert done["eligible_recipients"] == 0

    def test_recipient_list_filters_by_state(self, bulk: Bulk, env: Env) -> None:
        bulk.contact("Ok", "+923001414141")
        bulk.contact("Out", "+923001414142", opt_in_status="opted_out")
        run = bulk.start(bulk.active_job())
        bulk.run_to_end(run["id"])
        excluded = bulk.recipients(run["id"], state="excluded")
        assert [(r["display_name"], r["reason"]) for r in excluded] == [("Out", "opted_out")]
        sent = bulk.recipients(run["id"], state="submitted")
        assert sent[0]["delivery"] == "accepted"
        page = env.client.get(
            env.url(f"/bulk/runs/{run['id']}/recipients"), params={"limit": 1}, headers=env.headers
        ).json()
        assert len(page["items"]) == 1
        assert page["next_cursor"] is not None


# --- access and tenancy --------------------------------------------------------------------------


class TestAccess:
    def test_agents_cannot_use_bulk(self, bulk: Bulk, env: Env, factory: Factory) -> None:
        job = bulk.create_job()
        agent = factory.login(factory.member(_org(env), OrganizationRole.AGENT))
        assert env.client.get(env.url("/bulk/jobs"), headers=agent).status_code == 403
        assert env.client.get(env.url("/bulk/runs"), headers=agent).status_code == 403
        assert (
            env.client.post(
                env.url(f"/bulk/jobs/{job['id']}/runs"), json={"expected_version": 1}, headers=agent
            ).status_code
            == 403
        )
        manager = factory.login(factory.member(_org(env), OrganizationRole.MANAGER))
        assert env.client.get(env.url("/bulk/jobs"), headers=manager).status_code == 200

    def test_other_organizations_see_nothing(self, bulk: Bulk, env: Env, factory: Factory) -> None:
        bulk.contact("Customer", "+923001515151")
        job = bulk.active_job()
        run = bulk.start(job)
        bulk.run_to_end(run["id"])
        other, other_headers = factory.org_with_admin()
        for path in (f"/bulk/jobs/{job['id']}", f"/bulk/runs/{run['id']}"):
            assert (
                env.client.get(
                    org_url(env.organization_id, path), headers=other_headers
                ).status_code
                == 404
            )
            assert env.client.get(org_url(other.id, path), headers=other_headers).status_code == 404
        assert (
            env.client.post(
                org_url(other.id, f"/bulk/runs/{run['id']}/cancel"), headers=other_headers
            ).status_code
            == 404
        )
        theirs = env.client.get(org_url(other.id, "/bulk/runs"), headers=other_headers).json()
        assert theirs["items"] == []

        bind_tenant(env.db, other.id)
        for table in (
            "bulk_jobs",
            "bulk_job_versions",
            "bulk_runs",
            "bulk_run_recipients",
            "bulk_run_events",
        ):
            assert env.db.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table  # noqa: S608
        bind_tenant(env.db, env.organization_id)
        assert env.db.scalar(text("SELECT count(*) FROM bulk_run_recipients")) == 1

    def test_a_job_cannot_use_another_organizations_number(
        self, bulk: Bulk, env: Env, factory: Factory
    ) -> None:
        other, other_headers = factory.org_with_admin()
        response = env.client.post(
            org_url(other.id, "/bulk/jobs"),
            json={"name": "Borrowed", "definition": bulk.definition()},
            headers=other_headers,
        )
        assert response.status_code == 422
        assert response.json()["error"]["details"]["reason"] == "phone_number_not_found"


# --- wiring --------------------------------------------------------------------------------------


def test_bulk_queue_and_event_route() -> None:
    assert QueueName.BULK.value == BULK_QUEUE
    route = EVENT_ROUTES[RUN_CREATED][0]
    assert route.task_name == PREPARE_RUN_CREATED
    assert route.queue is QueueName.BULK
