"""Phase 4b building blocks without a database: file rules, storage, and Meta's media calls."""

from __future__ import annotations

import hashlib
import io
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
import httpx2 as httpx
import pytest
from botocore.config import Config
from botocore.stub import Stubber

from app.core.config import Settings
from app.infrastructure.meta import MetaApiError, MetaAppCredentials, MetaGraphClient
from app.infrastructure.meta.errors import MediaTooLargeError, MetaTransientError
from app.infrastructure.meta.fake import LOOKASIDE_HOST, FakeMeta
from app.infrastructure.storage import (
    InMemoryObjectStorage,
    ObjectNotFoundError,
    S3ObjectStorage,
    StorageUnavailableError,
    attachment_disposition,
    tenant_key,
)
from app.modules.messaging.media_types import (
    MediaRejected,
    check_content,
    kind_for_upload,
    max_bytes,
    normalize_mime,
    safe_filename,
)
from app.modules.messaging.models import MediaKind

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 60
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 60
PDF = b"%PDF-1.7\n" + b"x" * 60
OGG = b"OggS" + b"\x00" * 60
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 60
V4 = Config(signature_version="s3v4", s3={"addressing_style": "path"})
HTML = b"<!doctype html><script>alert(1)</script>"


# --- file rules ----------------------------------------------------------------------------------


class TestFileRules:
    @pytest.mark.parametrize(
        ("kind", "mime", "head"),
        [
            (MediaKind.IMAGE, "image/jpeg", JPEG),
            (MediaKind.IMAGE, "image/png", PNG),
            (MediaKind.AUDIO, "audio/ogg; codecs=opus", OGG),  # a WhatsApp voice note
            (MediaKind.VIDEO, "video/mp4", MP4),
            (MediaKind.DOCUMENT, "application/pdf", PDF),
            (MediaKind.DOCUMENT, "text/plain", "héllo, wörld\n".encode()),
        ],
    )
    def test_allowed_types_with_matching_bytes_pass(
        self, kind: MediaKind, mime: str, head: bytes
    ) -> None:
        assert check_content(kind, mime, head) == normalize_mime(mime)

    @pytest.mark.parametrize(
        ("kind", "mime", "head", "reason"),
        [
            (MediaKind.IMAGE, "image/svg+xml", b"<svg/>", "type_not_allowed"),  # can run script
            (MediaKind.DOCUMENT, "text/html", HTML, "type_not_allowed"),
            (MediaKind.IMAGE, "image/png", HTML, "content_does_not_match_type"),  # renamed file
            (MediaKind.IMAGE, "image/jpeg", PNG, "content_does_not_match_type"),
            (MediaKind.DOCUMENT, "text/plain", b"MZ\x00\x00binary", "content_does_not_match_type"),
            (MediaKind.DOCUMENT, "application/pdf", b"", "content_does_not_match_type"),
            (MediaKind.IMAGE, "application/pdf", PDF, "type_not_allowed"),  # wrong kind
        ],
    )
    def test_other_types_and_disguised_files_are_refused(
        self, kind: MediaKind, mime: str, head: bytes, reason: str
    ) -> None:
        with pytest.raises(MediaRejected) as caught:
            check_content(kind, mime, head)
        assert caught.value.reason == reason

    def test_upload_kind_comes_from_the_declared_type(self) -> None:
        assert kind_for_upload("IMAGE/PNG") is MediaKind.IMAGE
        assert kind_for_upload("application/pdf") is MediaKind.DOCUMENT
        with pytest.raises(MediaRejected):
            kind_for_upload("image/webp")  # stickers are only received
        with pytest.raises(MediaRejected):
            kind_for_upload("application/x-msdownload")

    def test_each_kind_has_its_own_size_limit(self, settings: Settings) -> None:
        assert max_bytes(settings, MediaKind.IMAGE) == 5 * 1024 * 1024
        assert max_bytes(settings, MediaKind.DOCUMENT) == 100 * 1024 * 1024
        assert max_bytes(settings, MediaKind.STICKER) < max_bytes(settings, MediaKind.IMAGE)

    @pytest.mark.parametrize(
        ("name", "mime", "expected"),
        [
            ("report.pdf", "application/pdf", "report.pdf"),
            ("../../etc/passwd", "text/plain", "passwd.txt"),
            ("C:\\Users\\a\\photo.png", "image/png", "photo.png"),
            ("invoice.pdf.exe", "application/pdf", "invoice.pdf.pdf"),  # extension from real type
            ('bad"name\r\n.pdf', "application/pdf", "bad_name_.pdf"),
            ("...", "application/pdf", "fallback.pdf"),
            (None, "image/jpeg", "fallback.jpg"),
        ],
    )
    def test_file_names_are_made_safe(self, name: str | None, mime: str, expected: str) -> None:
        assert safe_filename(name, mime=mime, fallback_stem="fallback") == expected

    def test_long_file_names_are_capped(self) -> None:
        name = safe_filename("a" * 1000 + ".pdf", mime="application/pdf", fallback_stem="x")
        assert len(name) == 200


# --- storage -------------------------------------------------------------------------------------


class TestStorage:
    def test_keys_are_one_prefix_per_organization(self) -> None:
        organization, media = uuid4(), uuid4()
        assert tenant_key(organization, "media", media) == f"org/{organization}/media/{media}"
        with pytest.raises(ValueError, match="invalid storage area"):
            tenant_key(organization, "../media", media)

    def test_download_header_cannot_be_broken_by_the_file_name(self) -> None:
        header = attachment_disposition('évil"\r\nX-Injected: 1.pdf')
        assert "\r" not in header and "\n" not in header
        assert header.startswith('attachment; filename="')
        assert "filename*=UTF-8''%C3%A9vil%22%0D%0AX-Injected%3A%201.pdf" in header

    def test_in_memory_store_round_trip(self) -> None:
        storage = InMemoryObjectStorage()
        storage.put("org/a/media/1", io.BytesIO(b"hello"), size=5, content_type="text/plain")
        assert storage.open("org/a/media/1").read() == b"hello"
        url = storage.download_url(
            "org/a/media/1", expires_in=300, filename="a.txt", content_type="text/plain"
        )
        query = parse_qs(urlsplit(url).query)
        assert query["response-content-disposition"][0].startswith("attachment;")
        assert "signature" in query
        storage.delete("org/a/media/1")
        storage.delete("org/a/media/1")  # deleting twice is fine
        with pytest.raises(ObjectNotFoundError):
            storage.open("org/a/media/1")
        storage.fail_next = 1
        with pytest.raises(StorageUnavailableError):
            storage.open("org/a/media/1")

    def _s3(self) -> tuple[S3ObjectStorage, Stubber]:
        client = boto3.client(
            "s3",
            region_name="us-east-1",
            endpoint_url="http://minio:9000",
            aws_access_key_id="test-key",  # gitleaks:allow  # not a real key
            aws_secret_access_key="test-secret",  # gitleaks:allow  # not a real key
            config=V4,
        )
        signer = boto3.client(
            "s3",
            region_name="us-east-1",
            endpoint_url="http://localhost:9000",
            aws_access_key_id="test-key",  # gitleaks:allow  # not a real key
            aws_secret_access_key="test-secret",  # gitleaks:allow  # not a real key
            config=V4,
        )
        return S3ObjectStorage(bucket="media", client=client, signing_client=signer), Stubber(
            client
        )

    def test_s3_errors_become_ours(self) -> None:
        storage, stub = self._s3()
        stub.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404)
        stub.add_client_error("get_object", service_error_code="SlowDown", http_status_code=503)
        stub.add_client_error(
            "put_object", service_error_code="InternalError", http_status_code=500
        )  # noqa: E501
        with stub:
            with pytest.raises(ObjectNotFoundError):
                storage.open("org/a/media/1")
            with pytest.raises(StorageUnavailableError):
                storage.open("org/a/media/1")
            with pytest.raises(StorageUnavailableError):
                storage.put("org/a/media/1", io.BytesIO(b"x"), size=1, content_type="text/plain")

    def test_s3_links_are_signed_for_the_public_endpoint_and_force_a_download(self) -> None:
        storage, _ = self._s3()
        url = storage.download_url(
            "org/a/media/1", expires_in=300, filename="photo.jpg", content_type="image/jpeg"
        )
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        assert parts.netloc == "localhost:9000"
        assert parts.path == "/media/org/a/media/1"
        assert query["X-Amz-Expires"] == ["300"]
        assert query["response-content-disposition"][0].startswith("attachment;")
        assert query["response-content-type"] == ["image/jpeg"]


# --- Meta's media calls --------------------------------------------------------------------------


def make_client(fake: FakeMeta, **kwargs: Any) -> MetaGraphClient:
    return MetaGraphClient(
        base_url="https://graph.test",
        api_version="v27.0",
        credentials=MetaAppCredentials(FakeMeta.APP_ID, FakeMeta.APP_SECRET),
        transport=fake.transport(),
        retry_delay_seconds=0,
        **kwargs,
    )


class TestMetaMedia:
    TOKEN = FakeMeta.token_for_code("fake-standard-msg")

    def test_get_then_download_a_received_file(self) -> None:
        fake = FakeMeta()
        client = make_client(fake)
        media_id = fake.add_media(JPEG, "image/jpeg", phone_number_id="111")
        info = client.get_media(self.TOKEN, media_id, phone_number_id="111")
        assert info.mime_type == "image/jpeg"
        assert info.sha256 == hashlib.sha256(JPEG).hexdigest()
        assert info.url not in repr(info)  # the link is a credential while it lives
        sink = io.BytesIO()
        assert client.download_media(self.TOKEN, info.url, sink, max_bytes=1000) == len(JPEG)
        assert sink.getvalue() == JPEG

    def test_another_number_cannot_read_the_file(self) -> None:
        fake = FakeMeta()
        media_id = fake.add_media(JPEG, "image/jpeg", phone_number_id="111")
        with pytest.raises(MetaApiError):
            make_client(fake).get_media(self.TOKEN, media_id, phone_number_id="222")

    def test_download_stops_at_the_size_limit(self) -> None:
        fake = FakeMeta()
        client = make_client(fake)
        info = client.get_media(self.TOKEN, fake.add_media(JPEG, "image/jpeg"), phone_number_id="1")
        with pytest.raises(MediaTooLargeError):
            client.download_media(self.TOKEN, info.url, io.BytesIO(), max_bytes=10)

    @pytest.mark.parametrize(
        "url",
        [
            "https://attacker.example/file",  # our token must never go anywhere else
            f"http://{LOOKASIDE_HOST}/file",  # not https
        ],
    )
    def test_download_refuses_other_hosts(self, url: str) -> None:
        fake = FakeMeta()
        with pytest.raises(MetaApiError) as caught:
            make_client(fake).download_media(self.TOKEN, url, io.BytesIO(), max_bytes=10)
        assert caught.value.meta_message == "media url host not allowed"
        assert fake.downloads == []

    def test_expired_link_is_temporary(self) -> None:
        fake = FakeMeta()
        client = make_client(fake)
        media_id = fake.add_media(JPEG, "image/jpeg")
        info = client.get_media(self.TOKEN, media_id, phone_number_id="1")
        fake.expired_media_links.add(media_id)
        with pytest.raises(MetaTransientError):
            client.download_media(self.TOKEN, info.url, io.BytesIO(), max_bytes=1000)

    def test_upload_gives_meta_a_copy(self) -> None:
        fake = FakeMeta()
        phone = FakeMeta.phone_id(self.TOKEN)
        media_id = make_client(fake).upload_media(
            self.TOKEN, phone, io.BytesIO(PDF), mime_type="application/pdf", filename="a.pdf"
        )
        assert fake.media[media_id].content == PDF
        assert fake.media[media_id].mime_type == "application/pdf"
        assert fake.media[media_id].phone_number_id == phone


def test_meta_transport_error_on_download_is_temporary() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = MetaGraphClient(
        base_url="https://graph.test",
        api_version="v27.0",
        credentials=MetaAppCredentials(FakeMeta.APP_ID, FakeMeta.APP_SECRET),
        transport=httpx.MockTransport(broken),
        retry_delay_seconds=0,
    )
    with pytest.raises(MetaTransientError):
        client.download_media("t", f"https://{LOOKASIDE_HOST}/x", io.BytesIO(), max_bytes=10)
