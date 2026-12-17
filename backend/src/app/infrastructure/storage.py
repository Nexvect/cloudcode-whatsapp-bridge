"""Object storage for files (Phase 4b media now, CSV imports and exports in Phase 5).

One small interface, two implementations:

* ``S3ObjectStorage``: any S3-compatible store. MinIO in docker-compose, AWS S3 (or similar)
  in production. The API and workers reach it at ``STORAGE_ENDPOINT_URL``; browsers reach it
  at ``STORAGE_PUBLIC_ENDPOINT_URL``, which is only used to SIGN download links.
* ``InMemoryObjectStorage``: a dict, for tests and quick local runs (refused outside local/test).

Rules for callers:

* Keys are built by our code (``tenant_key``), never from user input, so a file name can never
  climb into another tenant's prefix (``../``) or overwrite another file.
* The bucket is private. Browsers get a short-lived signed link, and only after the API has
  checked permissions. The link forces a download (``Content-Disposition: attachment``) with a
  content type from our allowlist, so a stored file can never run as a web page on our domain.
* Network problems raise ``StorageUnavailableError`` (a ``TransientError``: workers retry).
"""

from __future__ import annotations

import hashlib
import hmac
import io
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import IO, TYPE_CHECKING, Protocol
from urllib.parse import quote, urlencode
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorKind, TransientError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_READ_CHUNK = 1024 * 1024


class ObjectNotFoundError(AppError):
    kind = ErrorKind.NOT_FOUND
    code = "STORED_OBJECT_NOT_FOUND"
    default_message = "The stored file was not found."


class StorageUnavailableError(TransientError):
    code = "STORAGE_UNAVAILABLE"
    default_message = "File storage is temporarily unavailable. Please retry."


def tenant_key(organization_id: UUID, area: str, object_id: UUID) -> str:
    """``org/<organization id>/<area>/<object id>``: one prefix per organization."""
    if not area.isidentifier():
        msg = f"invalid storage area {area!r}"
        raise ValueError(msg)
    return f"org/{organization_id}/{area}/{object_id}"


def attachment_disposition(filename: str) -> str:
    """``attachment`` with an RFC 6266 UTF-8 file name (quoted, so it cannot break the header)."""
    ascii_name = "".join(
        ch if ch.isascii() and ch.isprintable() and ch not in '"\\' else "_" for ch in filename
    )
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


class ObjectStorage(Protocol):
    def put(self, key: str, body: IO[bytes], *, size: int, content_type: str) -> None:
        """Store ``size`` bytes read from ``body`` (positioned at the start)."""

    def open(self, key: str) -> IO[bytes]:
        """Read a stored object. The caller closes the returned stream."""

    def delete(self, key: str) -> None:
        """Remove an object. Deleting a missing object is not an error."""

    def download_url(self, key: str, *, expires_in: int, filename: str, content_type: str) -> str:
        """A link a browser can use for ``expires_in`` seconds to download one object."""


# --- S3 ------------------------------------------------------------------------------------------


class S3ObjectStorage:
    def __init__(self, *, bucket: str, client: S3Client, signing_client: S3Client) -> None:
        self.bucket = bucket
        self._client = client
        self._signing_client = signing_client  # signs links for the PUBLIC endpoint; no network

    def put(self, key: str, body: IO[bytes], *, size: int, content_type: str) -> None:
        try:
            self._client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=body,
                ContentLength=size,
                ContentType=content_type,
            )
        except (BotoCoreError, ClientError) as exc:
            raise StorageUnavailableError(details={"operation": "put"}) from exc

    def open(self, key: str) -> IO[bytes]:
        try:
            response = self._client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                raise ObjectNotFoundError from exc
            raise StorageUnavailableError(details={"operation": "get"}) from exc
        except BotoCoreError as exc:
            raise StorageUnavailableError(details={"operation": "get"}) from exc
        stream: IO[bytes] = response["Body"]  # type: ignore[assignment]  # StreamingBody reads like a file
        return stream

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise StorageUnavailableError(details={"operation": "delete"}) from exc

    def download_url(self, key: str, *, expires_in: int, filename: str, content_type: str) -> str:
        return self._signing_client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ResponseContentDisposition": attachment_disposition(filename),
                "ResponseContentType": content_type,
            },
            ExpiresIn=expires_in,
        )

    def ensure_bucket(self) -> bool:
        """Create the bucket if it is missing (local development). Returns True if created."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self.bucket)
            return True
        return False


def _s3_client(settings: Settings, endpoint_url: str | None) -> S3Client:
    access_key = settings.storage_access_key_id
    secret_key = settings.storage_secret_access_key
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        region_name=settings.storage_region,
        aws_access_key_id=access_key.get_secret_value() if access_key else None,
        aws_secret_access_key=secret_key.get_secret_value() if secret_key else None,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},  # MinIO and most S3-compatible stores need it
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


# --- in memory (tests, local) --------------------------------------------------------------------


@dataclass
class StoredObject:
    data: bytes
    content_type: str


@dataclass
class InMemoryObjectStorage:
    """Behaves like the S3 store, minus the network. Links are signed with a local key so tests
    can check what a link would allow."""

    objects: dict[str, StoredObject] = field(default_factory=dict)
    fail_next: int = 0  # test hook: the next N operations raise StorageUnavailableError
    _link_key: bytes = b"in-memory-link-signing-key"

    def _maybe_fail(self, operation: str) -> None:
        if self.fail_next:
            self.fail_next -= 1
            raise StorageUnavailableError(details={"operation": operation})

    def put(self, key: str, body: IO[bytes], *, size: int, content_type: str) -> None:
        self._maybe_fail("put")
        data = body.read(size + 1)
        if len(data) != size:
            msg = "body size does not match"
            raise ValueError(msg)
        self.objects[key] = StoredObject(data, content_type)

    def open(self, key: str) -> IO[bytes]:
        self._maybe_fail("get")
        stored = self.objects.get(key)
        if stored is None:
            raise ObjectNotFoundError
        return io.BytesIO(stored.data)

    def delete(self, key: str) -> None:
        self._maybe_fail("delete")
        self.objects.pop(key, None)

    def download_url(self, key: str, *, expires_in: int, filename: str, content_type: str) -> str:
        expires = int(time.time()) + expires_in
        query = {
            "expires": str(expires),
            "response-content-disposition": attachment_disposition(filename),
            "response-content-type": content_type,
        }
        signature = hmac.new(
            self._link_key, f"{key}\n{urlencode(query)}".encode(), hashlib.sha256
        ).hexdigest()
        return f"memory://storage/{key}?{urlencode({**query, 'signature': signature})}"


# --- factory -------------------------------------------------------------------------------------


def build_object_storage(settings: Settings) -> ObjectStorage:
    if settings.storage_backend == "memory":
        return InMemoryObjectStorage()
    return S3ObjectStorage(
        bucket=settings.storage_bucket,
        client=_s3_client(settings, settings.storage_endpoint_url),
        signing_client=_s3_client(
            settings, settings.storage_public_endpoint_url or settings.storage_endpoint_url
        ),
    )


@lru_cache
def get_object_storage() -> ObjectStorage:
    return build_object_storage(get_settings())


def copy_stream(source: IO[bytes], target: IO[bytes]) -> int:
    """Copy in chunks; returns the number of bytes copied."""
    total = 0
    while chunk := source.read(_READ_CHUNK):
        target.write(chunk)
        total += len(chunk)
    return total
