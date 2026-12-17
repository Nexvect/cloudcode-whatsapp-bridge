"""WhatsApp onboarding end to end against the fake Meta (no live Meta calls in CI).

The API writes an outbox event; in production a Celery worker then runs the pipeline. Here the
test plays the worker and calls ``OnboardingPipeline.advance`` directly, on the same database.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.tenancy import platform_scope
from app.infrastructure.audit import AuditEvent
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.meta import MetaAppCredentials, MetaGraphClient, MetaTransientError
from app.infrastructure.meta.fake import FakeMeta
from app.infrastructure.outbox.models import OutboxEvent
from app.infrastructure.redis import get_redis
from app.modules.identity.models import OrganizationRole
from app.modules.organizations.models import Organization
from app.modules.whatsapp_accounts import (
    CredentialVault,
    SenderNotUsableError,
    resolve_sender,
)
from app.modules.whatsapp_accounts.models import (
    MetaConnection,
    MetaPhoneNumber,
    MetaTemplateSnapshot,
)
from app.modules.whatsapp_accounts.pipeline import OnboardingPipeline
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration


@pytest.fixture
def fake() -> FakeMeta:
    return FakeMeta()


@pytest.fixture
def meta(fake: FakeMeta) -> MetaGraphClient:
    return MetaGraphClient(
        base_url="https://graph.test",
        api_version="v27.0",
        credentials=MetaAppCredentials(fake.app_id, fake.app_secret),
        transport=fake.transport(),
        retry_delay_seconds=0,
    )


@pytest.fixture
def vault() -> CredentialVault:
    return CredentialVault(get_secret_box())


class Flow:
    """Drives one organization through onboarding: browser calls + the worker's part."""

    def __init__(
        self,
        client: TestClient,
        db: Session,
        meta: MetaGraphClient,
        vault: CredentialVault,
        organization: Organization,
        headers: dict[str, str],
    ) -> None:
        self.client, self.db, self.meta, self.vault = client, db, meta, vault
        self.organization, self.headers = organization, headers

    def url(self, path: str) -> str:
        return org_url(self.organization.id, f"/whatsapp{path}")

    def start(self, connection_id: str | None = None) -> dict[str, Any]:
        response = self.client.post(
            self.url("/onboarding-sessions"),
            json={"connection_id": connection_id} if connection_id else {},
            headers=self.headers,
        )
        assert response.status_code == 201, response.text
        return dict(response.json())

    def complete(self, started: dict[str, Any], code: str, **extra: Any) -> httpx.Response:
        return self.client.post(
            self.url(f"/onboarding-sessions/{started['session_id']}/complete"),
            json={"state": started["state"], "code": code, **extra},
            headers=self.headers,
        )

    def run_worker(self, connection_id: str) -> str | None:
        pipeline = OnboardingPipeline(
            self.db,
            organization_id=self.organization.id,
            client=self.meta,
            vault=self.vault,
            redis=get_redis(),
        )
        state = pipeline.advance(UUID(connection_id))
        return state.value if state else None

    def connect(self, code: str, **extra: Any) -> dict[str, Any]:
        started = self.start()
        response = self.complete(started, code, **extra)
        assert response.status_code == 202, response.text
        self.run_worker(started["connection_id"])
        return self.connection(started["connection_id"])

    def connection(self, connection_id: str) -> dict[str, Any]:
        response = self.client.get(self.url(f"/connections/{connection_id}"), headers=self.headers)
        assert response.status_code == 200, response.text
        return dict(response.json())


@pytest.fixture
def flow(
    client: TestClient,
    factory: Factory,
    db_session: Session,
    meta: MetaGraphClient,
    vault: CredentialVault,
) -> Flow:
    organization, headers = factory.org_with_admin()
    return Flow(client, db_session, meta, vault, organization, headers)


class TestStandardOnboarding:
    def test_happy_path_ends_active_with_numbers_and_templates(
        self, flow: Flow, fake: FakeMeta, db_session: Session
    ) -> None:
        started = flow.start()
        assert flow.connection(started["connection_id"])["state"] == "in_progress"

        response = flow.complete(started, "fake-standard-1")
        assert response.status_code == 202
        assert response.json()["state"] == "code_received"
        assert response.json()["is_working"] is True
        event = db_session.scalars(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == UUID(started["connection_id"]))
        ).one()
        assert event.event_type == "whatsapp.onboarding_code_received"
        assert "fake-standard-1" not in str(event.payload)  # the code is never in an event

        assert flow.run_worker(started["connection_id"]) == "active"
        connection = flow.connection(started["connection_id"])
        assert connection["mode"] == "standard"
        assert connection["granted_scopes"] == [
            "whatsapp_business_management",
            "whatsapp_business_messaging",
        ]
        [account] = connection["messaging_accounts"]
        assert account["business_name"] == "Fake Shoes"
        assert account["webhook_verified_at"] is not None
        [phone] = account["phone_numbers"]
        assert phone["platform_type"] == "CLOUD_API"
        assert phone["is_coexistence"] is False
        assert fake.registered == {phone["meta_phone_number_id"]}

        templates = flow.client.get(flow.url("/templates"), headers=flow.headers).json()
        assert {t["name"]: t["is_sendable"] for t in templates} == {
            "new_arrivals": False,  # PENDING in Meta: cannot be sent
            "order_update": True,
            "spring_sale": True,
        }

    def test_token_is_encrypted_and_never_returned(
        self, flow: Flow, vault: CredentialVault, db_session: Session
    ) -> None:
        connection = flow.connect("fake-standard-2")
        token = FakeMeta.token_for_code("fake-standard-2")
        responses = [
            flow.client.get(flow.url(path), headers=flow.headers).text
            for path in ("/connections", "/phone-numbers", "/templates")
        ]
        assert all(token not in body and "ciphertext" not in body for body in responses)
        row = db_session.get(MetaConnection, UUID(connection["id"]))
        assert row is not None and row.token_ciphertext is not None
        assert token not in row.token_ciphertext
        assert vault.token_for(row) == token

    def test_every_state_change_is_audited(self, flow: Flow, db_session: Session) -> None:
        connection = flow.connect("fake-standard-3")
        events = db_session.scalars(
            select(AuditEvent)
            .where(AuditEvent.entity_id == connection["id"])
            .order_by(AuditEvent.occurred_at, AuditEvent.id)
        ).all()
        path = [dict(e.summary["state"])["to"] for e in events]  # type: ignore[call-overload]
        assert path == [
            "in_progress",
            "code_received",
            "token_exchanged",
            "assets_discovered",
            "webhook_subscribed",
            "validating",
            "active",
        ]


class TestCoexistence:
    def test_coexistence_skips_registration_and_starts_sync(
        self, flow: Flow, fake: FakeMeta
    ) -> None:
        connection = flow.connect(
            "fake-coex-1",
            event="FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING",
            session_info={"is_on_biz_app": True},
        )
        assert connection["state"] == "active"
        assert connection["mode"] == "coexistence"
        [phone] = connection["messaging_accounts"][0]["phone_numbers"]
        assert phone["is_coexistence"] is True
        assert phone["max_messages_per_second"] == 20
        assert phone["coexistence_sync_state"] == "requested"
        assert phone["coexistence_sync_deadline_at"] is not None
        assert fake.registered == set()  # Coexistence numbers are never re-registered
        assert [t for _, t in fake.sync_requests] == ["smb_app_state_sync", "history"]


class TestOnboardingProblems:
    def test_wrong_or_reused_state_nonce_is_rejected(self, flow: Flow) -> None:
        started = flow.start()
        forged = flow.complete({**started, "state": "x" * 43}, "fake-standard-9")
        assert forged.status_code == 422
        assert forged.json()["error"]["code"] == "ONBOARDING_SESSION_INVALID"
        assert flow.complete(started, "fake-standard-9").status_code == 202
        replay = flow.complete(started, "fake-standard-9")
        assert replay.json()["error"]["code"] == "ONBOARDING_SESSION_INVALID"

    def test_cancel_then_reconnect_the_same_connection(self, flow: Flow) -> None:
        started = flow.start()
        cancelled = flow.client.post(
            flow.url(f"/onboarding-sessions/{started['session_id']}/cancel"),
            json={"state": started["state"], "reason": "cancelled", "current_step": "PHONE"},
            headers=flow.headers,
        )
        assert cancelled.status_code == 204
        connection = flow.connection(started["connection_id"])
        assert connection["state"] == "failed"
        assert connection["last_error_code"] == "SIGNUP_CANCELLED"

        again = flow.start(started["connection_id"])
        assert again["connection_id"] == started["connection_id"]
        flow.complete(again, "fake-standard-10")
        assert flow.run_worker(again["connection_id"]) == "active"

    def test_token_without_waba_access_needs_action(self, flow: Flow) -> None:
        connection = flow.connect("fake-noscope-1")
        assert connection["state"] == "action_required"
        assert connection["last_error_code"] == "NO_WHATSAPP_ACCOUNT_SHARED"
        assert connection["messaging_accounts"] == []

    def test_browser_cannot_add_an_account_the_token_was_not_granted(self, flow: Flow) -> None:
        connection = flow.connect(
            "fake-standard-11", session_info={"messaging_account_ids": ["123456789"]}
        )
        assert connection["state"] == "action_required"
        assert connection["last_error_code"] == "NO_WHATSAPP_ACCOUNT_SHARED"

    def test_expired_code_fails_with_a_clear_message(self, flow: Flow) -> None:
        connection = flow.connect("fake-badcode-1")
        assert connection["state"] == "failed"
        assert connection["last_error_code"] == "SIGNUP_CODE_REJECTED"
        assert "Connect again" in connection["last_error_message"]

    def test_meta_outage_keeps_progress_and_resumes(self, flow: Flow, fake: FakeMeta) -> None:
        code = "fake-standard-12"
        waba = FakeMeta.waba_id(FakeMeta.token_for_code(code))
        fake.fail_next[f"{waba}/subscribed_apps"] = (503, 2)
        started = flow.start()
        flow.complete(started, code)
        with pytest.raises(MetaTransientError):
            flow.run_worker(started["connection_id"])
        assert flow.connection(started["connection_id"])["state"] == "assets_discovered"
        assert flow.run_worker(started["connection_id"]) == "active"  # the Celery retry

    def test_a_waba_can_belong_to_only_one_organization(
        self,
        client: TestClient,
        factory: Factory,
        db_session: Session,
        meta: MetaGraphClient,
        vault: CredentialVault,
        flow: Flow,
    ) -> None:
        assert flow.connect("fake-standard-13")["state"] == "active"
        other_org, other_admin = factory.org_with_admin()
        other = Flow(client, db_session, meta, vault, other_org, other_admin)
        connection = other.connect("fake-standard-13")
        assert connection["state"] == "action_required"
        assert connection["last_error_code"] == "ACCOUNT_CONNECTED_ELSEWHERE"


class TestLifecycle:
    def test_health_check_flags_a_revoked_token(
        self, flow: Flow, fake: FakeMeta, meta: MetaGraphClient, vault: CredentialVault
    ) -> None:
        connection = flow.connect("fake-standard-20")
        fake.revoked_tokens.add(FakeMeta.token_for_code("fake-standard-20"))
        OnboardingPipeline(
            flow.db,
            organization_id=flow.organization.id,
            client=meta,
            vault=vault,
            redis=get_redis(),
        ).health_check(UUID(connection["id"]))
        assert flow.connection(connection["id"])["state"] == "action_required"

    def test_revalidate_refreshes_an_active_connection(self, flow: Flow) -> None:
        connection = flow.connect("fake-standard-21")
        response = flow.client.post(
            flow.url(f"/connections/{connection['id']}/revalidate"), headers=flow.headers
        )
        assert response.status_code == 202
        assert response.json()["state"] == "validating"
        assert flow.run_worker(connection["id"]) == "active"

    def test_disconnect_stops_sending_then_shreds_the_token(
        self, flow: Flow, fake: FakeMeta, vault: CredentialVault, db_session: Session
    ) -> None:
        connection = flow.connect("fake-standard-22")
        phone_id = UUID(connection["messaging_accounts"][0]["phone_numbers"][0]["id"])
        assert resolve_sender(db_session, flow.organization.id, phone_id, vault).meta_waba_id

        response = flow.client.delete(
            flow.url(f"/connections/{connection['id']}"), headers=flow.headers
        )
        assert response.status_code == 204
        with pytest.raises(SenderNotUsableError) as excinfo:
            resolve_sender(db_session, flow.organization.id, phone_id, vault)
        assert excinfo.value.details["reason"] == "number_disconnected"

        waba = connection["messaging_accounts"][0]["meta_waba_id"]
        OnboardingPipeline(
            db_session,
            organization_id=flow.organization.id,
            client=flow.meta,
            vault=vault,
            redis=get_redis(),
        ).cleanup_disconnected(UUID(connection["id"]), [waba])
        assert waba not in fake.subscribed
        row = db_session.get(MetaConnection, UUID(connection["id"]))
        assert row is not None and row.token_ciphertext is None

    def test_paused_number_cannot_send(
        self, flow: Flow, vault: CredentialVault, db_session: Session
    ) -> None:
        connection = flow.connect("fake-standard-23")
        phone_id = connection["messaging_accounts"][0]["phone_numbers"][0]["id"]
        response = flow.client.patch(
            flow.url(f"/phone-numbers/{phone_id}"),
            json={"sending_paused": True},
            headers=flow.headers,
        )
        assert response.json()["sending_paused"] is True
        with pytest.raises(SenderNotUsableError) as excinfo:
            resolve_sender(db_session, flow.organization.id, UUID(phone_id), vault)
        assert excinfo.value.details["reason"] == "number_paused"
        sender = repr(  # resume and resolve: the token must not appear in a repr
            flow.client.patch(
                flow.url(f"/phone-numbers/{phone_id}"),
                json={"sending_paused": False},
                headers=flow.headers,
            )
            and resolve_sender(db_session, flow.organization.id, UUID(phone_id), vault)
        )
        assert "fake-token" not in sender


class TestTemplateSync:
    def test_changes_snapshots_and_removals(
        self, flow: Flow, fake: FakeMeta, db_session: Session
    ) -> None:
        connection = flow.connect("fake-standard-30")
        account_id = connection["messaging_accounts"][0]["id"]

        def changed(_query: dict[str, str]) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "900000000000001",
                            "name": "order_update",
                            "language": "en_US",
                            "category": "UTILITY",
                            "status": "APPROVED",
                            "components": [
                                {"type": "BODY", "text": "Your order {{1}} has shipped."}
                            ],
                        }
                    ]
                },
            )

        setattr(fake, "_templates", changed)  # noqa: B010  # swap the fake's template list
        from app.modules.whatsapp_accounts.pipeline import sync_account_templates  # noqa: PLC0415

        assert (
            sync_account_templates(
                db_session,
                organization_id=flow.organization.id,
                messaging_account_id=UUID(account_id),
                client=flow.meta,
                vault=flow.vault,
            )
            == 1
        )
        templates = flow.client.get(
            flow.url("/templates?include_removed=true"), headers=flow.headers
        ).json()
        removed = {t["name"] for t in templates if t["removed_at"] is not None}
        assert removed == {"spring_sale", "new_arrivals"}  # kept, marked removed, not deleted
        with platform_scope(db_session):
            snapshots = db_session.scalars(select(MetaTemplateSnapshot)).all()
        order_update = [s for s in snapshots if s.content["name"] == "order_update"]
        assert len(order_update) == 2  # the old text and the new text are both kept

    def test_sync_now_endpoint_queues_work(self, flow: Flow, db_session: Session) -> None:
        connection = flow.connect("fake-standard-31")
        account_id = connection["messaging_accounts"][0]["id"]
        response = flow.client.post(
            flow.url(f"/messaging-accounts/{account_id}/templates/sync"), headers=flow.headers
        )
        assert response.status_code == 202
        assert db_session.scalars(
            select(OutboxEvent).where(OutboxEvent.event_type == "whatsapp.template_sync_requested")
        ).first()


class TestAccess:
    def test_role_rules(self, flow: Flow, factory: Factory) -> None:
        manager = factory.login(factory.member(flow.organization, OrganizationRole.MANAGER))
        agent = factory.login(factory.member(flow.organization, OrganizationRole.AGENT))
        assert flow.client.get(flow.url("/connections"), headers=manager).status_code == 200
        assert (
            flow.client.post(flow.url("/onboarding-sessions"), json={}, headers=manager).status_code
            == 403
        )
        assert flow.client.get(flow.url("/connections"), headers=agent).status_code == 403

    def test_other_organization_sees_nothing(self, flow: Flow, factory: Factory) -> None:
        connection = flow.connect("fake-standard-40")
        _other, outsider = factory.org_with_admin()
        response = flow.client.get(flow.url(f"/connections/{connection['id']}"), headers=outsider)
        assert response.status_code == 404  # not a member: the organization is not revealed

    def test_rls_hides_registry_rows_from_other_tenants(
        self, flow: Flow, factory: Factory, db_session: Session
    ) -> None:
        flow.connect("fake-standard-41")
        other = factory.organization()
        from app.db.tenancy import set_tenant_context  # noqa: PLC0415

        set_tenant_context(db_session, other.id)
        assert db_session.scalars(select(MetaPhoneNumber)).all() == []


def test_no_schema_can_carry_a_secret(client: TestClient) -> None:
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    whatsapp = {
        name: schema
        for name, schema in schemas.items()
        if name in {"ConnectionRead", "MessagingAccountRead", "PhoneNumberRead", "TemplateRead"}
    }
    assert len(whatsapp) == 4
    for name, schema in whatsapp.items():
        for field in schema["properties"]:
            assert "ciphertext" not in field and "pin" not in field, (name, field)
            assert field in {"token_expires_at", "token_last_validated_at"} or (
                "token" not in field
            ), (name, field)
