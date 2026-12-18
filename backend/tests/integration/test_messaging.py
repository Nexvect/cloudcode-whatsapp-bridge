"""Phase 4 end to end against the fake Meta: webhooks in, messages out (spec sections 9-11).

The test plays the workers: it calls the webhook processor and ``Deliverer`` directly, on the
same database transaction the API uses. No live Meta calls.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.audit import AuditEvent
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.meta import MetaAppCredentials, MetaGraphClient
from app.infrastructure.meta.fake import FakeMeta
from app.infrastructure.rate_limit import TokenBucket
from app.infrastructure.redis import get_redis
from app.modules.identity.models import PlatformRole
from app.modules.messaging import StatusTargetNotFoundError
from app.modules.messaging.models import (
    Conversation,
    Message,
    MessageDirection,
    MessageSource,
    MessageStatusEvent,
    ProcessingState,
    ProviderStatus,
)
from app.modules.messaging.outbound import Deliverer, DeliveryOutcome, sweep
from app.modules.messaging.tasks import OUTBOUND_QUEUE
from app.modules.webhooks.models import WebhookEvent, WebhookProcessingState
from app.modules.webhooks.processor import mark_failed, process_webhook_event
from app.modules.webhooks.receiver import sign
from app.modules.whatsapp_accounts import CredentialVault
from app.modules.whatsapp_accounts.models import MetaPhoneNumber, MetaTemplate, SyncState
from app.workers.event_routes import EVENT_ROUTES
from app.workers.queues import QueueName
from tests.integration.test_whatsapp_accounts import Flow
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration

APP_SECRET = "test-app-secret-for-webhooks"  # gitleaks:allow  # test-only value
VERIFY_TOKEN = "test-verify-token-0123456789"  # gitleaks:allow  # test-only value
CUSTOMER = "923001234567"


@pytest.fixture
def test_settings(settings: Settings, app: FastAPI) -> Settings:
    configured = settings.model_copy(
        update={
            "meta_app_secret": SecretStr(APP_SECRET),
            "meta_webhook_verify_token": SecretStr(VERIFY_TOKEN),
        }
    )
    app.dependency_overrides[get_settings] = lambda: configured
    return configured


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


@dataclass
class Env:
    """One organization with a connected, sendable number, and helpers that play Meta and
    the workers."""

    client: TestClient
    db: Session
    settings: Settings
    fake: FakeMeta
    meta: MetaGraphClient
    organization_id: UUID
    headers: dict[str, str]
    phone: MetaPhoneNumber
    waba_id: str

    # --- Meta side ---------------------------------------------------------------------------

    def post_webhook(
        self, value: dict[str, Any], *, field: str = "messages", secret: str = APP_SECRET
    ) -> httpx.Response:
        body = json.dumps(
            {
                "object": "whatsapp_business_account",
                "entry": [{"id": self.waba_id, "changes": [{"field": field, "value": value}]}],
            }
        ).encode()
        return self.client.post(
            "/api/v1/webhooks/meta",
            content=body,
            headers={"X-Hub-Signature-256": sign(body, secret), "Content-Type": "application/json"},
        )

    def metadata(self) -> dict[str, str]:
        return {
            "display_phone_number": "923000000000",
            "phone_number_id": self.phone.meta_phone_number_id,
        }

    def customer_says(
        self,
        body: str,
        *,
        wamid: str,
        wa_id: str | None = CUSTOMER,
        bsuid: str | None = None,
        timestamp: int | None = None,
    ) -> httpx.Response:
        message: dict[str, Any] = {
            "id": wamid,
            "timestamp": str(timestamp if timestamp is not None else int(time.time())),
            "type": "text",
            "text": {"body": body},
        }
        contact: dict[str, Any] = {"profile": {"name": "Ali"}}
        if wa_id:
            message["from"] = wa_id
            contact["wa_id"] = wa_id
        if bsuid:
            message["from_user_id"] = bsuid
            contact["user_id"] = bsuid
        return self.post_webhook(
            {
                "messaging_product": "whatsapp",
                "metadata": self.metadata(),
                "contacts": [contact],
                "messages": [message],
            }
        )

    def status(
        self, wamid: str, status: str, *, at: int | None = None, callback: str | None = None
    ) -> httpx.Response:
        entry: dict[str, Any] = {
            "id": wamid,
            "status": status,
            "timestamp": str(at or int(time.time())),
            "recipient_id": CUSTOMER,
        }
        if callback:
            entry["biz_opaque_callback_data"] = callback
        return self.post_webhook(
            {"messaging_product": "whatsapp", "metadata": self.metadata(), "statuses": [entry]}
        )

    # --- workers -----------------------------------------------------------------------------

    def process_webhooks(self) -> list[WebhookProcessingState]:
        with platform_scope(self.db):
            pending = list(
                self.db.scalars(
                    select(WebhookEvent.id)
                    .where(WebhookEvent.processing_state == WebhookProcessingState.RECEIVED)
                    .order_by(WebhookEvent.received_at, WebhookEvent.id)
                )
            )
        states = [process_webhook_event(self.db, event_id) for event_id in pending]
        self.db.commit()
        return states

    def deliverer(self, settings: Settings | None = None) -> Deliverer:
        return Deliverer(
            self.db,
            settings or self.settings,
            client=self.meta,
            vault=CredentialVault(get_secret_box()),
            bucket=TokenBucket(get_redis()),
        )

    def deliver(self, message_id: UUID | str) -> DeliveryOutcome:
        return self.deliverer().deliver(self.organization_id, UUID(str(message_id))).outcome

    # --- API -----------------------------------------------------------------------------------

    def url(self, path: str) -> str:
        return org_url(self.organization_id, path)

    def conversation_id(self) -> str:
        response = self.client.get(self.url("/conversations"), headers=self.headers)
        assert response.status_code == 200, response.text
        return str(response.json()["items"][0]["id"])

    def reply(
        self, conversation_id: str, message: dict[str, Any], *, key: str | None = None
    ) -> httpx.Response:
        headers = dict(self.headers)
        if key:
            headers["Idempotency-Key"] = key
        return self.client.post(
            self.url(f"/conversations/{conversation_id}/messages"),
            json={"message": message},
            headers=headers,
        )

    def template_id(self, name: str = "order_update") -> str:
        bind_tenant(self.db, self.organization_id)
        return str(
            self.db.scalars(
                select(MetaTemplate.id).where(
                    MetaTemplate.organization_id == self.organization_id,
                    MetaTemplate.name == name,
                )
            ).one()
        )

    def message(self, message_id: UUID | str) -> Message:
        bind_tenant(self.db, self.organization_id)
        return self.db.scalars(
            select(Message)
            .where(Message.id == UUID(str(message_id)))
            .execution_options(populate_existing=True)
        ).one()

    def open_conversation(self) -> str:
        assert self.customer_says("hi", wamid="wamid.IN-open").status_code == 200
        self.process_webhooks()
        return self.conversation_id()

    def queued_reply(self, body: str = "Your order ships today", key: str | None = None) -> str:
        conversation_id = self.open_conversation() if not self._has_conversation() else None
        response = self.reply(
            conversation_id or self.conversation_id(), {"type": "text", "text": body}, key=key
        )
        assert response.status_code == 202, response.text
        return str(response.json()["id"])

    def _has_conversation(self) -> bool:
        response = self.client.get(self.url("/conversations"), headers=self.headers)
        return bool(response.json()["items"])


@pytest.fixture
def env(
    client: TestClient,
    factory: Factory,
    db_session: Session,
    meta: MetaGraphClient,
    fake: FakeMeta,
    test_settings: Settings,
) -> Iterator[Env]:
    organization, headers = factory.org_with_admin()
    vault = CredentialVault(get_secret_box())
    flow = Flow(client, db_session, meta, vault, organization, headers)
    connection = flow.connect("fake-standard-msg")
    assert connection["state"] == "active", connection
    bind_tenant(db_session, organization.id)
    phone = db_session.scalars(
        select(MetaPhoneNumber).where(MetaPhoneNumber.organization_id == organization.id)
    ).one()
    token = FakeMeta.token_for_code("fake-standard-msg")
    yield Env(
        client=client,
        db=db_session,
        settings=test_settings,
        fake=fake,
        meta=meta,
        organization_id=organization.id,
        headers=headers,
        phone=phone,
        waba_id=FakeMeta.waba_id(token),
    )


# --- the webhook endpoint ------------------------------------------------------------------------


class TestWebhookEndpoint:
    def test_verification_handshake(self, client: TestClient, test_settings: Settings) -> None:
        params = {"hub.mode": "subscribe", "hub.challenge": "12345", "hub.verify_token": ""}
        ok = client.get(
            "/api/v1/webhooks/meta", params={**params, "hub.verify_token": VERIFY_TOKEN}
        )
        assert ok.status_code == 200
        assert ok.text == "12345"
        wrong = client.get("/api/v1/webhooks/meta", params={**params, "hub.verify_token": "nope"})
        assert wrong.status_code == 403
        assert "12345" not in wrong.text

    def test_valid_signature_is_stored_once(self, env: Env) -> None:
        # Meta retries with the very same payload, so the timestamp must not move between posts.
        sent_at = int(time.time())
        assert env.customer_says("hello", wamid="wamid.IN1", timestamp=sent_at).status_code == 200
        assert env.customer_says("hello", wamid="wamid.IN1", timestamp=sent_at).status_code == 200
        with platform_scope(env.db):
            rows = env.db.scalar(select(func.count()).select_from(WebhookEvent))
        assert rows == 1

    @pytest.mark.parametrize("case", ["missing", "tampered", "wrong_secret"])
    def test_bad_signature_is_rejected_and_not_stored(self, env: Env, case: str) -> None:
        body = json.dumps({"object": "whatsapp_business_account", "entry": []}).encode()
        headers = {"Content-Type": "application/json"}
        if case == "tampered":
            headers["X-Hub-Signature-256"] = sign(b'{"other": true}', APP_SECRET)
        elif case == "wrong_secret":
            headers["X-Hub-Signature-256"] = sign(body, "not-the-app-secret")
        response = env.client.post("/api/v1/webhooks/meta", content=body, headers=headers)
        assert response.status_code == 401
        with platform_scope(env.db):
            assert env.db.scalar(select(func.count()).select_from(WebhookEvent)) == 0

    def test_oversized_body_is_refused(self, env: Env) -> None:
        body = b"x" * (env.settings.meta_webhook_max_body_bytes + 1)
        response = env.client.post(
            "/api/v1/webhooks/meta",
            content=body,
            headers={"X-Hub-Signature-256": sign(body, APP_SECRET)},
        )
        assert response.status_code == 413

    def test_unknown_number_is_unmapped(self, env: Env) -> None:
        value = {
            "metadata": {"phone_number_id": "399999999999999"},
            "contacts": [{"wa_id": CUSTOMER}],
            "messages": [
                {"id": "wamid.X", "from": CUSTOMER, "timestamp": "1700000000", "type": "text"}
            ],
        }
        assert env.post_webhook(value).status_code == 200
        assert env.process_webhooks() == [WebhookProcessingState.UNMAPPED]

    def test_unknown_field_is_kept_as_unsupported(self, env: Env) -> None:
        assert env.post_webhook({"x": 1}, field="some_new_field").status_code == 200
        assert env.process_webhooks() == [WebhookProcessingState.UNSUPPORTED]


# --- inbound -------------------------------------------------------------------------------------


class TestInbound:
    def test_customer_message_opens_a_conversation_with_a_window(self, env: Env) -> None:
        assert env.customer_says("Where is my order?", wamid="wamid.IN1").status_code == 200
        assert env.process_webhooks() == [WebhookProcessingState.PROCESSED]

        conversations = env.client.get(env.url("/conversations"), headers=env.headers).json()
        assert len(conversations["items"]) == 1
        conversation = conversations["items"][0]
        assert conversation["window_open"] is True
        assert conversation["unread_count"] == 1
        assert conversation["last_message_preview"] == "Where is my order?"
        assert conversation["customer"]["identifier_value"] == CUSTOMER
        assert conversation["customer"]["profile_name"] == "Ali"

        messages = env.client.get(
            env.url(f"/conversations/{conversation['id']}/messages"), headers=env.headers
        ).json()["items"]
        assert [m["content"]["body"] for m in messages] == ["Where is my order?"]
        assert messages[0]["direction"] == "inbound"

    def test_duplicate_webhook_produces_one_message(self, env: Env) -> None:
        env.customer_says("hello", wamid="wamid.DUP")
        env.process_webhooks()
        # Same wamid in a differently shaped delivery (new dedup key): still one message.
        env.post_webhook(
            {
                "metadata": env.metadata(),
                "contacts": [{"wa_id": CUSTOMER}],
                "messages": [
                    {"id": "wamid.DUP", "from": CUSTOMER, "timestamp": "1", "type": "text"}
                ],
            }
        )
        env.process_webhooks()
        bind_tenant(env.db, env.organization_id)
        assert env.db.scalar(select(func.count()).select_from(Message)) == 1

    def test_bsuid_only_customer_is_stored_but_cannot_be_texted_yet(self, env: Env) -> None:
        env.customer_says("hi", wamid="wamid.B1", wa_id=None, bsuid="PK.BSUID.123")
        assert env.process_webhooks() == [WebhookProcessingState.PROCESSED]
        conversation = env.client.get(env.url("/conversations"), headers=env.headers).json()[
            "items"
        ][0]
        assert conversation["customer"]["identifier_type"] == "bsuid"
        response = env.reply(conversation["id"], {"type": "text", "text": "hello"})
        assert response.status_code == 422
        assert response.json()["error"]["details"]["reason"] == "recipient_has_no_phone_number"

    def test_coexistence_echo_is_stored_and_never_sent(self, env: Env) -> None:
        echo = {
            "metadata": env.metadata(),
            "message_echoes": [
                {
                    "id": "wamid.ECHO1",
                    "from": "923000000000",
                    "to": CUSTOMER,
                    "timestamp": str(int(time.time())),
                    "type": "text",
                    "text": {"body": "Sent from the phone app"},
                }
            ],
        }
        assert env.post_webhook(echo, field="smb_message_echoes").status_code == 200
        assert env.process_webhooks() == [WebhookProcessingState.PROCESSED]
        bind_tenant(env.db, env.organization_id)
        message = env.db.scalars(select(Message)).one()
        assert message.direction is MessageDirection.OUTBOUND
        assert message.source is MessageSource.WHATSAPP_BUSINESS_APP
        assert message.processing_state is ProcessingState.ACCEPTED_BY_META
        assert env.deliver(message.id) is DeliveryOutcome.SKIPPED
        assert env.fake.sent_messages == []

    def test_history_import_never_reopens_or_counts_unread(self, env: Env) -> None:
        env.phone.coexistence_sync_state = SyncState.REQUESTED
        env.db.commit()
        history = {
            "metadata": env.metadata(),
            "history": [
                {
                    "metadata": {"progress": 100},
                    "threads": [
                        {
                            "id": CUSTOMER,
                            "messages": [
                                {
                                    "id": "wamid.H1",
                                    "from": CUSTOMER,
                                    "timestamp": "1600000000",
                                    "type": "text",
                                    "text": {"body": "old question"},
                                },
                                {
                                    "id": "wamid.H2",
                                    "from": "923000000000",
                                    "timestamp": "1600000100",
                                    "type": "text",
                                    "text": {"body": "old answer"},
                                },
                            ],
                        }
                    ],
                }
            ],
        }
        assert env.post_webhook(history, field="history").status_code == 200
        assert env.process_webhooks() == [WebhookProcessingState.PROCESSED]
        conversation = env.client.get(env.url("/conversations"), headers=env.headers).json()[
            "items"
        ][0]
        assert conversation["unread_count"] == 0
        assert conversation["window_open"] is False  # old messages open no reply window
        bind_tenant(env.db, env.organization_id)
        imported = sorted(
            (m.direction.value, m.source.value) for m in env.db.scalars(select(Message))
        )
        assert imported == [("inbound", "history_sync"), ("outbound", "history_sync")]
        env.db.refresh(env.phone)
        assert env.phone.coexistence_sync_state is SyncState.COMPLETED


# --- statuses ------------------------------------------------------------------------------------


class TestStatuses:
    def test_out_of_order_statuses_never_move_backwards(self, env: Env) -> None:
        message_id = env.queued_reply()
        assert env.deliver(message_id) is DeliveryOutcome.ACCEPTED
        wamid = env.fake.sent_messages[0]["wamid"]
        now = int(time.time())
        env.status(wamid, "read", at=now + 2)
        env.status(wamid, "delivered", at=now + 1)
        env.status(wamid, "read", at=now + 2)  # duplicate delivery of the same status
        env.process_webhooks()
        message = env.message(message_id)
        assert message.provider_status is ProviderStatus.READ
        assert message.read_at is not None
        assert message.delivered_at is not None
        events = env.db.scalar(select(func.count()).select_from(MessageStatusEvent))
        assert events == 2  # read once, delivered once

    def test_status_before_the_send_result_is_matched_by_our_id(self, env: Env) -> None:
        message_id = env.queued_reply()
        message = env.message(message_id)
        message.processing_state = ProcessingState.SENDING  # the worker is mid-call
        env.db.commit()
        env.status("wamid.EARLY", "sent", callback=message_id)
        env.process_webhooks()
        message = env.message(message_id)
        assert message.processing_state is ProcessingState.ACCEPTED_BY_META
        assert message.wamid == "wamid.EARLY"
        assert message.provider_status is ProviderStatus.SENT

    def test_status_for_a_message_not_stored_yet_is_retried_then_failed(self, env: Env) -> None:
        env.status("wamid.UNKNOWN", "delivered")
        with platform_scope(env.db):
            event_id = env.db.scalars(select(WebhookEvent.id)).one()
        with pytest.raises(StatusTargetNotFoundError):
            process_webhook_event(env.db, event_id)
        env.db.rollback()
        mark_failed(env.db, event_id, "status_target_not_found")
        env.db.commit()
        with platform_scope(env.db):
            event = env.db.get(WebhookEvent, event_id, populate_existing=True)
            assert event is not None
            assert event.processing_state is WebhookProcessingState.FAILED
            assert event.error_code == "status_target_not_found"


# --- sending -------------------------------------------------------------------------------------


class TestSending:
    def test_reply_is_queued_then_sent(self, env: Env) -> None:
        message_id = env.queued_reply("Thanks!")
        assert env.message(message_id).processing_state is ProcessingState.QUEUED
        assert env.deliver(message_id) is DeliveryOutcome.ACCEPTED
        sent = env.fake.sent_messages
        assert len(sent) == 1
        assert sent[0]["to"] == CUSTOMER
        assert sent[0]["text"]["body"] == "Thanks!"
        assert sent[0]["biz_opaque_callback_data"] == message_id
        message = env.message(message_id)
        assert message.processing_state is ProcessingState.ACCEPTED_BY_META
        assert message.wamid == sent[0]["wamid"]
        assert env.deliver(message_id) is DeliveryOutcome.SKIPPED  # a duplicate task: no-op
        assert len(env.fake.sent_messages) == 1

    def test_lost_answer_is_unknown_outcome_and_never_resent(self, env: Env) -> None:
        message_id = env.queued_reply()
        env.fake.timeout_after_send = 1
        assert env.deliver(message_id) is DeliveryOutcome.UNKNOWN_OUTCOME
        assert env.message(message_id).processing_state is ProcessingState.UNKNOWN_OUTCOME
        # Nothing automatic sends it again: not a second task, not the sweeper.
        assert env.deliver(message_id) is DeliveryOutcome.SKIPPED
        assert (env.organization_id, UUID(message_id)) not in sweep(env.db, env.settings).due
        assert len(env.fake.sent_messages) == 1

    def test_connection_refused_waits_then_sends(self, env: Env) -> None:
        message_id = env.queued_reply()
        env.fake.refuse_connection = 1
        assert env.deliver(message_id) is DeliveryOutcome.RETRY_WAIT
        message = env.message(message_id)
        assert message.processing_state is ProcessingState.RETRY_WAIT
        assert env.deliver(message_id) is DeliveryOutcome.SKIPPED  # not due yet
        message.next_attempt_at = utcnow() - timedelta(seconds=1)
        env.db.commit()
        assert (env.organization_id, UUID(message_id)) in sweep(env.db, env.settings).due
        assert env.deliver(message_id) is DeliveryOutcome.ACCEPTED
        assert len(env.fake.sent_messages) == 1
        assert env.message(message_id).attempt_count == 2

    def test_crashed_worker_leaves_sending_which_the_sweeper_flags(self, env: Env) -> None:
        message_id = env.queued_reply()
        message = env.message(message_id)
        message.processing_state = ProcessingState.SENDING
        message.sending_started_at = utcnow() - timedelta(hours=1)
        env.db.commit()
        result = sweep(env.db, env.settings)
        assert result.marked_unknown == 1
        message = env.message(message_id)
        assert message.processing_state is ProcessingState.UNKNOWN_OUTCOME
        assert message.last_error_code == "worker_lost"

    def test_meta_rejection_is_final(self, env: Env) -> None:
        message_id = env.queued_reply()
        env.fake.fail_next[f"{env.phone.meta_phone_number_id}/messages"] = (400, 131026)
        assert env.deliver(message_id) is DeliveryOutcome.REJECTED
        message = env.message(message_id)
        assert message.processing_state is ProcessingState.REJECTED
        assert message.last_error_code == "meta_131026"

    def test_closed_window_rejects_text_but_allows_a_template(self, env: Env) -> None:
        conversation_id = env.open_conversation()
        bind_tenant(env.db, env.organization_id)
        conversation = env.db.get(Conversation, UUID(conversation_id))
        assert conversation is not None
        conversation.window_expires_at = utcnow() - timedelta(minutes=1)
        env.db.commit()

        text_reply = env.reply(conversation_id, {"type": "text", "text": "hello"})
        assert text_reply.status_code == 422
        assert text_reply.json()["error"]["details"]["reason"] == "window_closed"

        template = {
            "type": "template",
            "template_id": env.template_id(),
            "body_parameters": ["Ali"],
        }
        response = env.reply(conversation_id, template)
        assert response.status_code == 202, response.text
        assert env.deliver(response.json()["id"]) is DeliveryOutcome.ACCEPTED
        sent = env.fake.sent_messages[0]
        assert sent["type"] == "template"
        assert sent["template"]["name"] == "order_update"

    def test_template_parameter_count_is_checked(self, env: Env) -> None:
        conversation_id = env.open_conversation()
        response = env.reply(
            conversation_id, {"type": "template", "template_id": env.template_id()}
        )
        assert response.status_code == 422
        assert response.json()["error"]["details"]["reason"] == "parameter_count_mismatch"

    def test_start_a_conversation_with_a_template(self, env: Env) -> None:
        response = env.client.post(
            env.url("/messages"),
            json={
                "phone_number_id": str(env.phone.id),
                "to": "+92 301 7654321",
                "template_id": env.template_id(),
                "body_parameters": ["Sara"],
            },
            headers=env.headers,
        )
        assert response.status_code == 202, response.text
        assert env.deliver(response.json()["id"]) is DeliveryOutcome.ACCEPTED
        assert env.fake.sent_messages[0]["to"] == "923017654321"

    def test_idempotency_key_replays_and_conflicts(self, env: Env) -> None:
        first = env.queued_reply("once", key="reply-key-0001")
        conversation_id = env.conversation_id()
        again = env.reply(conversation_id, {"type": "text", "text": "once"}, key="reply-key-0001")
        assert again.status_code == 200
        assert again.headers["Idempotent-Replayed"] == "true"
        assert again.json()["id"] == first
        other = env.reply(conversation_id, {"type": "text", "text": "twice"}, key="reply-key-0001")
        assert other.status_code == 409
        bind_tenant(env.db, env.organization_id)
        outbound = select(func.count()).where(Message.direction == MessageDirection.OUTBOUND)
        assert env.db.scalar(outbound.select_from(Message)) == 1

    def test_rate_limit_delays_the_next_send(self, env: Env) -> None:
        first = env.queued_reply("one")
        second = env.queued_reply("two")
        slow = env.settings.model_copy(update={"messaging_default_messages_per_second": 1})
        deliverer = env.deliverer(slow)
        assert deliverer.deliver(env.organization_id, UUID(first)).outcome is (
            DeliveryOutcome.ACCEPTED
        )
        result = deliverer.deliver(env.organization_id, UUID(second))
        assert result.outcome is DeliveryOutcome.RATE_LIMITED
        assert result.retry_in is not None
        assert result.retry_in > 0
        assert env.message(second).processing_state is ProcessingState.QUEUED
        assert len(env.fake.sent_messages) == 1


class TestUnknownOutcomeDecision:
    def _unknown(self, env: Env) -> str:
        message_id = env.queued_reply()
        env.fake.timeout_after_send = 1
        assert env.deliver(message_id) is DeliveryOutcome.UNKNOWN_OUTCOME
        return message_id

    def test_retry_sends_again_and_is_audited(self, env: Env) -> None:
        message_id = self._unknown(env)
        response = env.client.post(
            env.url(f"/messages/{message_id}/resolve"),
            json={"action": "retry", "reason": "Customer says it never arrived"},
            headers=env.headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["processing_state"] == "queued"
        assert env.deliver(message_id) is DeliveryOutcome.ACCEPTED
        assert len(env.fake.sent_messages) == 2  # a person chose this
        with platform_scope(env.db):
            actions = env.db.scalars(select(AuditEvent.action)).all()
        assert "messaging.unknown_outcome_resolved" in actions

    def test_abandon_and_only_from_unknown(self, env: Env) -> None:
        message_id = self._unknown(env)
        url = env.url(f"/messages/{message_id}/resolve")
        body = {"action": "abandon", "reason": "Customer got it"}
        assert (
            env.client.post(url, json=body, headers=env.headers).json()["processing_state"]
            == "abandoned"
        )
        again = env.client.post(url, json=body, headers=env.headers)
        assert again.status_code == 409


# --- kill switches -------------------------------------------------------------------------------


class TestKillSwitches:
    @pytest.fixture
    def staff(self, factory: Factory) -> dict[str, str]:
        return factory.login(factory.user(platform_role=PlatformRole.SUPER_ADMIN))

    @pytest.mark.parametrize("scope", ["platform", "organization"])
    def test_pause_holds_queued_messages_and_inbound_still_arrives(
        self, env: Env, staff: dict[str, str], scope: str
    ) -> None:
        message_id = env.queued_reply()
        path = (
            "/api/v1/platform/outbound-pauses/platform"
            if scope == "platform"
            else f"/api/v1/platform/outbound-pauses/organizations/{env.organization_id}"
        )
        paused = env.client.put(path, json={"reason": "incident 42"}, headers=staff)
        assert paused.status_code == 200, paused.text
        listed = env.client.get("/api/v1/platform/outbound-pauses", headers=staff).json()
        assert [p["scope"] for p in listed] == [scope]

        assert env.deliver(message_id) is DeliveryOutcome.HELD
        message = env.message(message_id)
        assert message.processing_state is ProcessingState.QUEUED
        assert message.last_error_code == f"paused_{scope}"
        new_reply = env.reply(env.conversation_id(), {"type": "text", "text": "more"})
        assert new_reply.status_code == 409
        assert env.customer_says("still there?", wamid="wamid.IN-paused").status_code == 200
        assert env.process_webhooks() == [WebhookProcessingState.PROCESSED]

        assert env.client.delete(path, headers=staff).status_code == 204
        message = env.message(message_id)
        message.next_attempt_at = utcnow()
        env.db.commit()
        assert env.deliver(message_id) is DeliveryOutcome.ACCEPTED
        assert len(env.fake.sent_messages) == 1

    def test_number_pause_holds(self, env: Env) -> None:
        message_id = env.queued_reply()
        env.phone.sending_paused = True
        env.db.commit()
        assert env.deliver(message_id) is DeliveryOutcome.HELD
        assert env.message(message_id).last_error_code == "paused_number"
        assert env.fake.sent_messages == []

    def test_org_admins_cannot_pause_the_platform(self, env: Env) -> None:
        response = env.client.put(
            "/api/v1/platform/outbound-pauses/platform", json={"reason": "x"}, headers=env.headers
        )
        assert response.status_code == 403


# --- tenancy -------------------------------------------------------------------------------------


class TestTenancy:
    def test_other_organization_cannot_see_conversations(self, env: Env, factory: Factory) -> None:
        conversation_id = env.open_conversation()
        other, other_headers = factory.org_with_admin()
        mine = env.client.get(
            org_url(env.organization_id, f"/conversations/{conversation_id}"),
            headers=other_headers,
        )
        assert mine.status_code == 404  # not a member
        theirs = env.client.get(
            org_url(other.id, f"/conversations/{conversation_id}"), headers=other_headers
        )
        assert theirs.status_code == 404

    def test_rls_hides_other_tenants_rows(self, env: Env, factory: Factory) -> None:
        env.open_conversation()
        other = factory.organization()
        bind_tenant(env.db, other.id)
        for table in ("contacts", "contact_channel_identities", "conversations", "messages"):
            count = env.db.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
            assert count == 0, table
        bind_tenant(env.db, env.organization_id)
        assert env.db.scalar(text("SELECT count(*) FROM messages")) == 1


# --- wiring --------------------------------------------------------------------------------------


def test_outbound_queue_name_matches_the_worker_queue() -> None:
    assert QueueName.OUTBOUND.value == OUTBOUND_QUEUE
    assert EVENT_ROUTES["messaging.outbound_queued"][0].queue is QueueName.OUTBOUND
    assert EVENT_ROUTES["webhooks.received"][0].queue is QueueName.WEBHOOKS
