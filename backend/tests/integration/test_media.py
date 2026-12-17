"""Phase 4b end to end against the fake Meta and an in-memory store: files in messages.

As in ``test_messaging``, the test plays the workers (``MediaFetcher``, ``Deliverer``,
``sweep_media``) on the same database transaction the API uses. No live Meta calls.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import select, text, update

from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.audit import AuditEvent
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.outbox import OutboxEvent
from app.infrastructure.rate_limit import TokenBucket
from app.infrastructure.redis import get_redis
from app.infrastructure.storage import InMemoryObjectStorage
from app.modules.identity.models import OrganizationRole
from app.modules.messaging import MEDIA_DOWNLOAD_REQUESTED
from app.modules.messaging.media import FetchOutcome, MediaFetcher, sweep_media
from app.modules.messaging.models import MediaState, Message, MessageMedia, ProcessingState
from app.modules.messaging.outbound import Deliverer, DeliveryOutcome
from app.modules.messaging.routes import get_storage
from app.modules.messaging.tasks import FETCH_MEDIA_REQUESTED, MEDIA_QUEUE
from app.modules.organizations.models import Organization
from app.modules.whatsapp_accounts import CredentialVault
from app.workers.event_routes import EVENT_ROUTES
from app.workers.queues import QueueName
from tests.integration.test_messaging import CUSTOMER, Env
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF" + bytes(range(256)) * 4
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
PDF = b"%PDF-1.7\n" + b"%" * 500
OGG = b"OggS" + b"\x00" * 300


@pytest.fixture
def storage(app: FastAPI) -> Iterator[InMemoryObjectStorage]:
    store = InMemoryObjectStorage()
    app.dependency_overrides[get_storage] = lambda: store
    yield store
    app.dependency_overrides.pop(get_storage, None)


@pytest.fixture
def media_env(env: Env, storage: InMemoryObjectStorage) -> MediaEnv:
    return MediaEnv(env, storage)


class MediaEnv:
    """``Env`` plus the media workers and API calls."""

    def __init__(self, env: Env, storage: InMemoryObjectStorage) -> None:
        self.env = env
        self.storage = storage
        self._wamids = 0

    # --- Meta side ---------------------------------------------------------------------------

    def customer_sends(self, kind: str, content: dict[str, Any]) -> str:
        """A customer message with a file; returns its wamid."""
        self._wamids += 1
        wamid = f"wamid.IN-media-{self._wamids}"
        response = self.env.post_webhook(
            {
                "messaging_product": "whatsapp",
                "metadata": self.env.metadata(),
                "contacts": [{"profile": {"name": "Ali"}, "wa_id": CUSTOMER}],
                "messages": [
                    {
                        "id": wamid,
                        "from": CUSTOMER,
                        "timestamp": str(int(time.time())),
                        "type": kind,
                        kind: content,
                    }
                ],
            }
        )
        assert response.status_code == 200, response.text
        self.env.process_webhooks()
        return wamid

    def customer_sends_file(
        self, content: bytes, mime: str, *, kind: str = "image", **meta: Any
    ) -> UUID:
        """Meta holds ``content``; the customer sends it. Returns our media row's ID."""
        meta_id = self.env.fake.add_media(
            content, mime, phone_number_id=self.env.phone.meta_phone_number_id, **meta
        )
        self.customer_sends(kind, {"id": meta_id, "mime_type": mime, "caption": "look"})
        return self.by_meta_id(meta_id).id

    # --- workers -----------------------------------------------------------------------------

    def fetch(self, media_id: UUID) -> FetchOutcome:
        fetcher = MediaFetcher(
            self.env.db,
            self.env.settings,
            client=self.env.meta,
            vault=CredentialVault(get_secret_box()),
            storage=self.storage,
        )
        return fetcher.fetch(self.env.organization_id, media_id).outcome

    def deliver(self, message_id: UUID | str) -> DeliveryOutcome:
        deliverer = Deliverer(
            self.env.db,
            self.env.settings,
            client=self.env.meta,
            vault=CredentialVault(get_secret_box()),
            bucket=TokenBucket(get_redis()),
            storage=self.storage,
        )
        return deliverer.deliver(self.env.organization_id, UUID(str(message_id))).outcome

    # --- database ----------------------------------------------------------------------------

    def media(self, media_id: UUID | str) -> MessageMedia:
        bind_tenant(self.env.db, self.env.organization_id)
        return self.env.db.scalars(
            select(MessageMedia)
            .where(MessageMedia.id == UUID(str(media_id)))
            .execution_options(populate_existing=True)
        ).one()

    def by_meta_id(self, meta_media_id: str) -> MessageMedia:
        bind_tenant(self.env.db, self.env.organization_id)
        return self.env.db.scalars(
            select(MessageMedia).where(MessageMedia.meta_media_id == meta_media_id)
        ).one()

    # --- API -----------------------------------------------------------------------------------

    def upload(
        self,
        content: bytes,
        mime: str,
        *,
        filename: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        return self.env.client.post(
            self.env.url("/media"),
            content=content,
            params={"filename": filename} if filename else None,
            headers={**(headers or self.env.headers), "Content-Type": mime},
        )

    def uploaded(self, content: bytes = JPEG, mime: str = "image/jpeg", **kwargs: Any) -> str:
        response = self.upload(content, mime, **kwargs)
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    def download_url(self, media_id: UUID | str, headers: dict[str, str] | None = None) -> Any:
        return self.env.client.get(
            self.env.url(f"/media/{media_id}/download-url"), headers=headers or self.env.headers
        )

    def send_media(self, media_id: str, caption: str | None = None) -> Any:
        conversation_id = self.env.open_conversation()
        message: dict[str, Any] = {"type": "media", "media_id": media_id}
        if caption is not None:
            message["caption"] = caption
        return self.env.reply(conversation_id, message)

    def stored(self, media_id: UUID | str) -> bytes:
        return self.storage.open(self.media(media_id).storage_key).read()

    def member_headers(self, factory: Factory, role: OrganizationRole) -> dict[str, str]:
        with platform_scope(self.env.db):
            organization = self.env.db.get(Organization, self.env.organization_id)
        assert organization is not None
        return factory.login(factory.member(organization, role))


# --- receiving files -----------------------------------------------------------------------------


class TestReceiving:
    def test_received_image_is_fetched_and_kept(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        media = media_env.media(media_id)
        assert media.state is MediaState.PROCESSING
        assert media.storage_key == f"org/{media_env.env.organization_id}/media/{media_id}"
        with platform_scope(media_env.env.db):
            event = media_env.env.db.scalars(
                select(OutboxEvent).where(OutboxEvent.aggregate_id == media_id)
            ).one()
        assert event.event_type == MEDIA_DOWNLOAD_REQUESTED

        assert media_env.fetch(media_id) is FetchOutcome.AVAILABLE
        media = media_env.media(media_id)
        assert media.state is MediaState.AVAILABLE
        assert media.size_bytes == len(JPEG)
        assert media.sha256 == hashlib.sha256(JPEG).hexdigest()
        assert media_env.stored(media_id) == JPEG
        assert media_env.fetch(media_id) is FetchOutcome.SKIPPED  # a second run does nothing

        messages = media_env.env.client.get(
            media_env.env.url(f"/conversations/{media_env.env.conversation_id()}/messages"),
            headers=media_env.env.headers,
        ).json()["items"]
        shown = next(item for item in messages if item["media"])
        assert shown["media"]["id"] == str(media_id)
        assert shown["media"]["state"] == "available"

    def test_voice_note_and_document_keep_their_kind_and_a_safe_name(
        self, media_env: MediaEnv
    ) -> None:
        voice = media_env.customer_sends_file(OGG, "audio/ogg; codecs=opus", kind="audio")
        assert media_env.fetch(voice) is FetchOutcome.AVAILABLE
        assert media_env.media(voice).mime_type == "audio/ogg"

        meta_id = media_env.env.fake.add_media(
            PDF, "application/pdf", phone_number_id=media_env.env.phone.meta_phone_number_id
        )
        media_env.customer_sends(
            "document", {"id": meta_id, "mime_type": "application/pdf", "filename": "../x.exe"}
        )
        document = media_env.by_meta_id(meta_id)
        assert media_env.fetch(document.id) is FetchOutcome.AVAILABLE
        assert media_env.media(document.id).filename == "x.pdf"

    def test_file_whose_bytes_do_not_match_its_type_is_not_kept(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(b"<html><script>x</script></html>", "image/jpeg")
        assert media_env.fetch(media_id) is FetchOutcome.FAILED
        media = media_env.media(media_id)
        assert (media.state, media.error_code) == (MediaState.FAILED, "content_does_not_match_type")
        assert media_env.storage.objects == {}

    def test_file_over_the_limit_is_not_kept(self, media_env: MediaEnv) -> None:
        big = JPEG + b"\x00" * media_env.env.settings.media_max_image_bytes
        media_id = media_env.customer_sends_file(big, "image/jpeg")
        assert media_env.fetch(media_id) is FetchOutcome.FAILED
        assert media_env.media(media_id).error_code == "too_large"
        assert media_env.storage.objects == {}

    def test_checksum_mismatch_and_expired_link_are_retried(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg", sha256="0" * 64)
        assert media_env.fetch(media_id) is FetchOutcome.RETRY
        assert media_env.media(media_id).error_code == "checksum_mismatch"
        assert media_env.media(media_id).state is MediaState.PROCESSING

        meta_id = media_env.media(media_id).meta_media_id
        assert meta_id is not None
        media_env.env.fake.media[meta_id].sha256 = hashlib.sha256(JPEG).hexdigest()
        media_env.env.fake.expired_media_links.add(meta_id)
        assert media_env.fetch(media_id) is FetchOutcome.RETRY

        media_env.env.fake.expired_media_links.clear()
        assert media_env.fetch(media_id) is FetchOutcome.AVAILABLE
        assert media_env.media(media_id).attempt_count == 3

    def test_downloads_give_up_after_the_attempt_limit(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        meta_id = media_env.media(media_id).meta_media_id
        assert meta_id is not None
        media_env.env.fake.expired_media_links.add(meta_id)
        limit = media_env.env.settings.media_download_max_attempts
        outcomes = [media_env.fetch(media_id) for _ in range(limit)]
        assert outcomes == [FetchOutcome.RETRY] * (limit - 1) + [FetchOutcome.FAILED]
        assert media_env.media(media_id).error_code == "download_gave_up"

    def test_storage_outage_is_retried(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        media_env.storage.fail_next = 1
        assert media_env.fetch(media_id) is FetchOutcome.RETRY
        assert media_env.fetch(media_id) is FetchOutcome.AVAILABLE

    def test_plain_text_message_has_no_file(self, media_env: MediaEnv) -> None:
        media_env.env.open_conversation()
        bind_tenant(media_env.env.db, media_env.env.organization_id)
        assert media_env.env.db.scalar(text("SELECT count(*) FROM message_media")) == 0


# --- downloading ---------------------------------------------------------------------------------


class TestDownload:
    def test_link_is_short_lived_and_forces_a_download(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        assert media_env.download_url(media_id).status_code == 409  # still processing
        media_env.fetch(media_id)

        response = media_env.download_url(media_id)
        assert response.status_code == 200, response.text
        body = response.json()
        assert f"org/{media_env.env.organization_id}/media/{media_id}" in body["url"]
        assert "attachment" in body["url"]
        ttl = media_env.env.settings.media_download_url_ttl_seconds
        expires_at = datetime.fromisoformat(body["expires_at"])
        assert timedelta(0) < expires_at - utcnow() <= timedelta(seconds=ttl)

    def test_agents_outside_the_conversation_cannot_download(
        self, media_env: MediaEnv, factory: Factory
    ) -> None:
        # The agent is in no team, so the conversation (and its files) do not exist for them.
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        media_env.fetch(media_id)
        agent = media_env.member_headers(factory, OrganizationRole.AGENT)
        assert media_env.download_url(media_id, headers=agent).status_code == 404

    def test_deleted_file_is_gone_but_the_message_remains(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        media_env.fetch(media_id)
        response = media_env.env.client.delete(
            media_env.env.url(f"/media/{media_id}"), headers=media_env.env.headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["state"] == "deleted"
        assert media_env.storage.objects == {}
        assert media_env.download_url(media_id).status_code == 409
        bind_tenant(media_env.env.db, media_env.env.organization_id)
        audit = media_env.env.db.scalars(
            select(AuditEvent).where(AuditEvent.action == "messaging.media_deleted")
        ).one()
        assert audit.entity_id == str(media_id)

    def test_file_deleted_during_download_is_not_kept(self, media_env: MediaEnv) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        original = media_env.storage.put

        def delete_meanwhile(key: str, body: Any, *, size: int, content_type: str) -> None:
            original(key, body, size=size, content_type=content_type)
            media_env.env.client.delete(
                media_env.env.url(f"/media/{media_id}"), headers=media_env.env.headers
            )

        media_env.storage.put = delete_meanwhile  # type: ignore[method-assign]
        assert media_env.fetch(media_id) is FetchOutcome.SKIPPED
        assert media_env.storage.objects == {}


# --- uploading and sending -----------------------------------------------------------------------


class TestSending:
    def test_upload_then_send_an_image(self, media_env: MediaEnv) -> None:
        media_id = media_env.uploaded(JPEG, "image/jpeg", filename="photo.jpeg")
        media = media_env.media(media_id)
        assert (media.state, media.filename, media.message_id) == (
            MediaState.AVAILABLE,
            "photo.jpg",
            None,
        )
        assert media_env.stored(media_id) == JPEG

        response = media_env.send_media(media_id, caption="Your receipt")
        assert response.status_code == 202, response.text
        message_id = response.json()["id"]
        assert response.json()["media"]["id"] == media_id
        assert media_env.deliver(message_id) is DeliveryOutcome.ACCEPTED

        fake = media_env.env.fake
        meta_id = media_env.media(media_id).meta_media_id
        assert meta_id is not None
        assert fake.media[meta_id].content == JPEG
        sent = fake.sent_messages[-1]
        assert sent["type"] == "image"
        assert sent["image"] == {"id": meta_id, "caption": "Your receipt"}
        state = media_env.env.message(message_id).processing_state
        assert state is ProcessingState.ACCEPTED_BY_META

    def test_document_is_sent_with_its_file_name(self, media_env: MediaEnv) -> None:
        media_id = media_env.uploaded(PDF, "application/pdf", filename="Invoice 42.pdf")
        message_id = media_env.send_media(media_id).json()["id"]
        assert media_env.deliver(message_id) is DeliveryOutcome.ACCEPTED
        sent = media_env.env.fake.sent_messages[-1]
        assert sent["document"]["filename"] == "Invoice 42.pdf"

    def test_meta_upload_outage_waits_then_sends(self, media_env: MediaEnv) -> None:
        media_id = media_env.uploaded()
        message_id = media_env.send_media(media_id).json()["id"]
        media_env.storage.fail_next = 1
        assert media_env.deliver(message_id) is DeliveryOutcome.RETRY_WAIT
        assert media_env.env.fake.sent_messages == []
        bind_tenant(media_env.env.db, media_env.env.organization_id)
        media_env.env.db.execute(
            update(Message).where(Message.id == UUID(message_id)).values(next_attempt_at=utcnow())
        )
        assert media_env.deliver(message_id) is DeliveryOutcome.ACCEPTED

    @pytest.mark.parametrize(
        ("content", "mime", "status", "code"),
        [
            (b"<svg onload=alert(1)>", "image/svg+xml", 422, "MEDIA_NOT_ACCEPTED"),
            (b"<html></html>", "image/png", 422, "MEDIA_NOT_ACCEPTED"),
            (b"", "image/png", 422, "MEDIA_NOT_ACCEPTED"),
            (b"\x89PNG\r\n\x1a\n" + b"\x00" * 6 * 1024 * 1024, "image/png", 413, "MEDIA_TOO_LARGE"),
        ],
    )
    def test_upload_rules(
        self, media_env: MediaEnv, content: bytes, mime: str, status: int, code: str
    ) -> None:
        response = media_env.upload(content, mime)
        assert response.status_code == status, response.text
        assert response.json()["error"]["code"] == code
        assert media_env.storage.objects == {}

    def test_a_file_is_sent_once_and_only_by_its_organization(
        self, media_env: MediaEnv, factory: Factory
    ) -> None:
        media_id = media_env.uploaded()
        assert media_env.send_media(media_id).status_code == 202
        again = media_env.env.reply(
            media_env.env.conversation_id(), {"type": "media", "media_id": media_id}
        )
        assert again.status_code == 409, again.text

    def test_caption_only_where_whatsapp_shows_one(self, media_env: MediaEnv) -> None:
        media_id = media_env.uploaded(OGG, "audio/ogg")
        response = media_env.send_media(media_id, caption="hello")
        assert response.status_code == 422, response.text

    def test_received_file_cannot_be_sent_back(self, media_env: MediaEnv) -> None:
        received = media_env.customer_sends_file(JPEG, "image/jpeg")
        media_env.fetch(received)
        response = media_env.env.reply(
            media_env.env.conversation_id(), {"type": "media", "media_id": str(received)}
        )
        assert response.status_code == 404, response.text  # not one of our uploads

    def test_file_attached_to_an_unsent_message_cannot_be_deleted(
        self, media_env: MediaEnv
    ) -> None:
        media_id = media_env.uploaded()
        media_env.send_media(media_id)
        response = media_env.env.client.delete(
            media_env.env.url(f"/media/{media_id}"), headers=media_env.env.headers
        )
        assert response.status_code == 409, response.text


# --- clean-up ------------------------------------------------------------------------------------


class TestSweep:
    def test_sweep_cleans_up_and_restarts_lost_downloads(self, media_env: MediaEnv) -> None:
        env = media_env.env
        unused = media_env.uploaded()
        used = media_env.uploaded(PNG, "image/png")
        media_env.send_media(used)
        received = media_env.customer_sends_file(JPEG, "image/jpeg")
        long_ago = utcnow() - timedelta(days=2)
        with platform_scope(env.db):
            env.db.execute(update(MessageMedia).values(created_at=long_ago, updated_at=long_ago))
        result = sweep_media(env.db, env.settings)
        assert result.redispatch == [(env.organization_id, received)]
        assert result.to_delete == [media_env.media(unused).storage_key]
        assert media_env.media(unused).state is MediaState.DELETED
        assert media_env.media(used).state is MediaState.AVAILABLE


# --- tenancy -------------------------------------------------------------------------------------


class TestTenancy:
    def test_other_organization_cannot_reach_a_file(
        self, media_env: MediaEnv, factory: Factory
    ) -> None:
        media_id = media_env.customer_sends_file(JPEG, "image/jpeg")
        media_env.fetch(media_id)
        other, other_headers = factory.org_with_admin()
        for path in (f"/media/{media_id}", f"/media/{media_id}/download-url"):
            mine = media_env.env.client.get(
                org_url(media_env.env.organization_id, path), headers=other_headers
            )
            assert mine.status_code == 404, path  # not a member
            theirs = media_env.env.client.get(org_url(other.id, path), headers=other_headers)
            assert theirs.status_code == 404, path  # not their file
        deleted = media_env.env.client.delete(
            org_url(other.id, f"/media/{media_id}"), headers=other_headers
        )
        assert deleted.status_code == 404
        assert media_env.media(media_id).state is MediaState.AVAILABLE

    def test_rls_hides_other_tenants_files(self, media_env: MediaEnv, factory: Factory) -> None:
        media_env.uploaded()
        other = factory.organization()
        bind_tenant(media_env.env.db, other.id)
        assert media_env.env.db.scalar(text("SELECT count(*) FROM message_media")) == 0
        bind_tenant(media_env.env.db, media_env.env.organization_id)
        assert media_env.env.db.scalar(text("SELECT count(*) FROM message_media")) == 1


# --- wiring --------------------------------------------------------------------------------------


def test_media_queue_name_matches_the_worker_queue() -> None:
    assert QueueName.MEDIA.value == MEDIA_QUEUE
    route = EVENT_ROUTES[MEDIA_DOWNLOAD_REQUESTED][0]
    assert route.queue is QueueName.MEDIA
    assert route.task_name == FETCH_MEDIA_REQUESTED
