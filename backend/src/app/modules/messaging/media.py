"""Files in messages (Phase 4b): images, voice notes and other audio, video, documents.

Where a file comes from, and the states it moves through (``MediaState``):

    received (customer, or Coexistence echo)        sent by an agent
    ---------------------------------------        ----------------
    webhook stores the message → PROCESSING         upload → UPLOADED
    worker asks Meta for a link, downloads,         bytes written to storage → AVAILABLE
      checks, stores our copy  → AVAILABLE          a message uses it; the sender gives
    a rule broken / gave up    → FAILED               Meta a copy just before sending
                     person deletes it → DELETED

Why we keep our own copy of received files: Meta's download links last minutes and its copy
of the file is deleted after about 30 days. Why the worker does the download: a webhook must be
answered fast, and a file can be 100 MB.

Everything a file must pass is in ``media_types`` (allowed types, sizes, a check of the first
bytes). Files are stored under ``org/<organization id>/media/<media id>``: one prefix per
organization, and the key never contains anything a user typed.

Meta and storage are called OUTSIDE database transactions, so no row lock is held while bytes
move over the network.
"""

from __future__ import annotations

import base64
import hashlib
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import IO, Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure import outbox
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.meta import (
    MediaTooLargeError as MetaMediaTooLargeError,
)
from app.infrastructure.meta import (
    MetaApiError,
    MetaGraphClient,
    MetaTransientError,
)
from app.infrastructure.storage import ObjectStorage, StorageUnavailableError, tenant_key
from app.modules.messaging.events import MEDIA_DOWNLOAD_REQUESTED
from app.modules.messaging.exceptions import (
    MediaNotAcceptedError,
    MediaNotAvailableError,
    MediaNotFoundError,
    MediaTooLargeError,
)
from app.modules.messaging.media_types import (
    HEAD_BYTES,
    MediaRejected,
    check_content,
    kind_for_upload,
    max_bytes,
    normalize_mime,
    safe_filename,
)
from app.modules.messaging.models import (
    MediaKind,
    MediaState,
    Message,
    MessageDirection,
    MessageMedia,
    ProcessingState,
)
from app.modules.whatsapp_accounts import CredentialVault, SenderNotUsableError, resolve_sender

logger = get_logger(__name__)

STORAGE_AREA = "media"
_SPOOL_IN_MEMORY_BYTES = 1024 * 1024  # bigger files go to a temporary file on disk
_MEDIA_KINDS = frozenset(kind.value for kind in MediaKind)
# States in which the sender may still need our stored copy.
_SEND_PENDING = frozenset(
    {
        ProcessingState.QUEUED,
        ProcessingState.SENDING,
        ProcessingState.RETRY_WAIT,
        ProcessingState.UNKNOWN_OUTCOME,
    }
)


@contextmanager
def spooled_file() -> Iterator[IO[bytes]]:
    """Somewhere to hold a file being moved: memory first, disk above 1 MB."""
    with tempfile.SpooledTemporaryFile(max_size=_SPOOL_IN_MEMORY_BYTES) as file:
        yield file


def _digest_and_head(file: IO[bytes]) -> tuple[str, bytes, int]:
    """SHA-256 (hex), the first bytes, and the size of a spooled file; leaves it rewound."""
    file.seek(0)
    head = file.read(HEAD_BYTES)
    digest = hashlib.sha256(head)
    size = len(head)
    while chunk := file.read(1024 * 1024):
        digest.update(chunk)
        size += len(chunk)
    file.seek(0)
    return digest.hexdigest(), head, size


def _matches_meta_sha256(claimed: str | None, actual_hex: str) -> bool | None:
    """Meta gives a file's SHA-256 in hex (media endpoint) or base64 (some webhooks).
    Returns None when Meta gave nothing we can compare."""
    if not claimed:
        return None
    claimed = claimed.strip()
    if len(claimed) == 64:  # noqa: PLR2004  # hex
        return claimed.lower() == actual_hex
    try:
        decoded = base64.b64decode(claimed, validate=True)
    except ValueError:
        return None
    return decoded.hex() == actual_hex if len(decoded) == 32 else None  # noqa: PLR2004


# --- recording a received file ---------------------------------------------------------------


def register_received_media(
    session: Session,
    organization_id: UUID,
    *,
    message_id: UUID,
    direction: MessageDirection,
    message_type: str,
    content: dict[str, Any],
) -> UUID | None:
    """Called when a message with a file is stored from a webhook. Records the file as
    PROCESSING and asks a worker (through the outbox) to fetch our copy. Returns its ID, or
    None when the message carries no file we keep."""
    meta_media_id = content.get("id")
    if message_type not in _MEDIA_KINDS or not isinstance(meta_media_id, str | int):
        return None
    kind = MediaKind(message_type)
    media_id = uuid4()
    mime = normalize_mime(content.get("mime_type")) or None
    filename = content.get("filename") if kind is MediaKind.DOCUMENT else None
    session.add(
        MessageMedia(
            id=media_id,
            organization_id=organization_id,
            message_id=message_id,
            direction=direction,
            kind=kind,
            state=MediaState.PROCESSING,
            meta_media_id=str(meta_media_id),
            mime_type=mime,
            filename=safe_filename(str(filename), mime=mime or "", fallback_stem=str(media_id))
            if filename
            else None,
            storage_key=tenant_key(organization_id, STORAGE_AREA, media_id),
        )
    )
    outbox.add_event(
        session,
        event_type=MEDIA_DOWNLOAD_REQUESTED,
        aggregate_type="message_media",
        aggregate_id=media_id,
        organization_id=organization_id,
        payload={"media_id": str(media_id)},
    )
    return media_id


# --- the download worker -----------------------------------------------------------------------


class FetchOutcome(StrEnum):
    SKIPPED = "skipped"  # not PROCESSING any more (done, failed or deleted meanwhile)
    AVAILABLE = "available"
    RETRY = "retry"  # a temporary problem: try again after ``retry_in`` seconds
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class FetchResult:
    outcome: FetchOutcome
    retry_in: float | None = None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class _Job:
    kind: MediaKind
    meta_media_id: str
    meta_phone_number_id: str
    access_token: str
    declared_mime: str | None
    storage_key: str
    attempt: int

    def __repr__(self) -> str:  # keep the token out of logs and tracebacks
        return f"_Job(kind={self.kind!r}, attempt={self.attempt})"


class _Permanent(Exception):  # noqa: N818  # internal signal, never leaves this module
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Retry(Exception):  # noqa: N818  # internal signal, never leaves this module
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class MediaFetcher:
    """Downloads one received file from Meta into our storage. Safe to run twice for the
    same file: only a PROCESSING row is worked on, and the object key is fixed per file."""

    def __init__(
        self,
        session: Session,
        settings: Settings,
        *,
        client: MetaGraphClient,
        vault: CredentialVault,
        storage: ObjectStorage,
    ) -> None:
        self.session = session
        self.settings = settings
        self.client = client
        self.vault = vault
        self.storage = storage

    def _lock(self, organization_id: UUID, media_id: UUID) -> MessageMedia | None:
        return self.session.scalars(
            select(MessageMedia)
            .where(MessageMedia.organization_id == organization_id, MessageMedia.id == media_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one_or_none()

    def fetch(self, organization_id: UUID, media_id: UUID) -> FetchResult:  # noqa: PLR0911
        bind_tenant(self.session, organization_id)
        job = self._start(organization_id, media_id)
        self.session.commit()  # the attempt is counted before any network call
        if isinstance(job, FetchResult):
            return job

        try:
            with spooled_file() as file:
                mime, sha256_hex, size = self._download(job, file)
                file.seek(0)
                self.storage.put(job.storage_key, file, size=size, content_type=mime)
        except _Permanent as exc:
            return self._finish_failed(organization_id, media_id, exc.code)
        except _Retry as exc:
            return self._finish_retry(organization_id, media_id, job.attempt, exc.code)
        except (MetaTransientError, StorageUnavailableError) as exc:
            return self._finish_retry(organization_id, media_id, job.attempt, exc.code.lower())
        except MetaApiError as exc:
            code = f"meta_{exc.meta_code or exc.error_kind.value}"
            return self._finish_failed(organization_id, media_id, code)

        media = self._lock(organization_id, media_id)
        if media is None or media.state is not MediaState.PROCESSING:
            # Deleted while we downloaded: do not leave the copy behind.
            self.session.commit()
            self.storage.delete(job.storage_key)
            return FetchResult(FetchOutcome.SKIPPED)
        now = utcnow()
        media.state = MediaState.AVAILABLE
        media.mime_type = mime
        media.size_bytes = size
        media.sha256 = sha256_hex
        media.available_at = now
        media.error_code = None
        if media.filename:
            media.filename = safe_filename(media.filename, mime=mime, fallback_stem=str(media.id))
        self.session.commit()
        return FetchResult(FetchOutcome.AVAILABLE)

    def _start(self, organization_id: UUID, media_id: UUID) -> _Job | FetchResult:
        media = self._lock(organization_id, media_id)
        if media is None or media.state is not MediaState.PROCESSING:
            return FetchResult(FetchOutcome.SKIPPED)
        if media.attempt_count >= self.settings.media_download_max_attempts:
            return self._fail(media, "download_gave_up")
        if media.meta_media_id is None or media.message_id is None:  # pragma: no cover
            return self._fail(media, "meta_media_id_missing")
        message = self.session.scalars(
            select(Message).where(
                Message.organization_id == organization_id, Message.id == media.message_id
            )
        ).one()
        try:
            sender = resolve_sender(
                self.session,
                organization_id,
                message.phone_number_id,
                self.vault,
                allow_paused=True,
            )
        except SenderNotUsableError as exc:
            # No working connection to Meta for this number. Its files cannot be fetched.
            return self._fail(media, f"sender_{exc.details.get('reason', 'unknown')}")
        media.attempt_count += 1
        return _Job(
            kind=media.kind,
            meta_media_id=media.meta_media_id,
            meta_phone_number_id=sender.meta_phone_number_id,
            access_token=sender.access_token,
            declared_mime=media.mime_type,
            storage_key=media.storage_key,
            attempt=media.attempt_count,
        )

    def _download(self, job: _Job, file: IO[bytes]) -> tuple[str, str, int]:
        limit = max_bytes(self.settings, job.kind)
        info = self.client.get_media(
            job.access_token, job.meta_media_id, phone_number_id=job.meta_phone_number_id
        )
        mime = normalize_mime(info.mime_type) or normalize_mime(job.declared_mime)
        if info.file_size is not None and info.file_size > limit:
            raise _Permanent("too_large")
        try:
            self.client.download_media(job.access_token, info.url, file, max_bytes=limit)
        except MetaMediaTooLargeError as exc:
            raise _Permanent("too_large") from exc
        sha256_hex, head, size = _digest_and_head(file)
        if _matches_meta_sha256(info.sha256, sha256_hex) is False:
            # Corrupted or swapped in transit. A fresh download may well succeed.
            raise _Retry("checksum_mismatch")
        try:
            mime = check_content(job.kind, mime, head)
        except MediaRejected as exc:
            raise _Permanent(exc.reason) from exc
        return mime, sha256_hex, size

    def _fail(self, media: MessageMedia, code: str) -> FetchResult:
        media.state = MediaState.FAILED
        media.error_code = code[:64]
        logger.warning("messaging.media_failed", media_id=str(media.id), error_code=code)
        return FetchResult(FetchOutcome.FAILED, error_code=code)

    def _finish_failed(self, organization_id: UUID, media_id: UUID, code: str) -> FetchResult:
        media = self._lock(organization_id, media_id)
        if media is None or media.state is not MediaState.PROCESSING:
            self.session.commit()
            return FetchResult(FetchOutcome.SKIPPED)
        result = self._fail(media, code)
        self.session.commit()
        return result

    def _finish_retry(
        self, organization_id: UUID, media_id: UUID, attempt: int, code: str
    ) -> FetchResult:
        media = self._lock(organization_id, media_id)
        if media is None or media.state is not MediaState.PROCESSING:
            self.session.commit()
            return FetchResult(FetchOutcome.SKIPPED)
        if attempt >= self.settings.media_download_max_attempts:
            result = self._fail(media, "download_gave_up")
        else:
            media.error_code = code[:64]  # the last problem, for support; state stays
            result = FetchResult(FetchOutcome.RETRY, float(min(300, 10 * 2 ** (attempt - 1))))
        self.session.commit()
        return result


# --- an agent's upload -------------------------------------------------------------------------


def upload_limit(settings: Settings, declared_mime: str) -> tuple[MediaKind, int]:
    """The kind a file of this type is sent as, and its size limit. Lets the API refuse a
    wrong type or an oversized ``Content-Length`` before reading the body."""
    try:
        kind = kind_for_upload(declared_mime)
    except MediaRejected as exc:
        raise MediaNotAcceptedError(
            details={"reason": exc.reason, "content_type": normalize_mime(declared_mime)[:127]}
        ) from exc
    return kind, max_bytes(settings, kind)


def store_upload(  # one parameter per thing an upload needs
    session: Session,
    settings: Settings,
    storage: ObjectStorage,
    organization_id: UUID,
    *,
    file: IO[bytes],
    declared_mime: str,
    filename: str | None,
    created_by_user_id: UUID | None,
) -> MessageMedia:
    """Check an uploaded file (already read into ``file``) and store it.

    UPLOADED is committed before the bytes go to storage, so a crash in between leaves a row
    the sweeper finds and cleans up, never an object nobody knows about.
    """
    kind, limit = upload_limit(settings, declared_mime)
    sha256_hex, head, size = _digest_and_head(file)
    if size > limit:
        raise MediaTooLargeError(details={"max_bytes": limit, "kind": kind.value})
    if size == 0:
        raise MediaNotAcceptedError(details={"reason": "empty_file"})
    try:
        mime = check_content(kind, declared_mime, head)
    except MediaRejected as exc:
        raise MediaNotAcceptedError(details={"reason": exc.reason}) from exc

    media_id = uuid4()
    media = MessageMedia(
        id=media_id,
        organization_id=organization_id,
        direction=MessageDirection.OUTBOUND,
        kind=kind,
        state=MediaState.UPLOADED,
        mime_type=mime,
        filename=safe_filename(filename, mime=mime, fallback_stem=f"{kind.value}-{media_id}"),
        size_bytes=size,
        sha256=sha256_hex,
        storage_key=tenant_key(organization_id, STORAGE_AREA, media_id),
        created_by_user_id=created_by_user_id,
    )
    session.add(media)
    session.commit()
    try:
        storage.put(media.storage_key, file, size=size, content_type=mime)
    except StorageUnavailableError:
        media.state = MediaState.FAILED
        media.error_code = "storage_unavailable"
        session.commit()
        raise
    media.state = MediaState.AVAILABLE
    media.available_at = utcnow()
    session.commit()
    return media


# --- reading, links, deleting ------------------------------------------------------------------


def get_media(session: Session, organization_id: UUID, media_id: UUID) -> MessageMedia:
    media = session.scalars(
        select(MessageMedia).where(
            MessageMedia.organization_id == organization_id, MessageMedia.id == media_id
        )
    ).one_or_none()
    if media is None:  # another organization's file looks exactly like a missing one
        raise MediaNotFoundError
    return media


def media_for_messages(
    session: Session, organization_id: UUID, message_ids: set[UUID]
) -> dict[UUID, MessageMedia]:
    if not message_ids:
        return {}
    rows = session.scalars(
        select(MessageMedia).where(
            MessageMedia.organization_id == organization_id,
            MessageMedia.message_id.in_(message_ids),
        )
    )
    return {row.message_id: row for row in rows if row.message_id is not None}


@dataclass(frozen=True, slots=True)
class DownloadLink:
    url: str
    expires_at: datetime


def download_link(
    session: Session,
    settings: Settings,
    storage: ObjectStorage,
    organization_id: UUID,
    media_id: UUID,
) -> DownloadLink:
    """A short-lived link to our stored copy. The caller has already checked permissions;
    the link itself is the only credential, so it lives minutes (``MEDIA_DOWNLOAD_URL_TTL``)."""
    media = get_media(session, organization_id, media_id)
    if media.state is not MediaState.AVAILABLE or media.mime_type is None:
        raise MediaNotAvailableError(details={"state": media.state.value})
    ttl = settings.media_download_url_ttl_seconds
    expires_at = utcnow() + timedelta(seconds=ttl)
    url = storage.download_url(
        media.storage_key,
        expires_in=ttl,
        filename=media.filename
        or safe_filename(
            None, mime=media.mime_type, fallback_stem=f"{media.kind.value}-{media.id}"
        ),
        content_type=media.mime_type,
    )
    return DownloadLink(url=url, expires_at=expires_at)


def delete_media(
    session: Session,
    storage: ObjectStorage,
    organization_id: UUID,
    media_id: UUID,
    *,
    actor: AuditActor,
) -> MessageMedia:
    """Remove our stored copy. The row stays (DELETED) so the conversation still shows that a
    file was there. A file waiting to be sent cannot be deleted from under the sender."""
    media = session.scalars(
        select(MessageMedia)
        .where(MessageMedia.organization_id == organization_id, MessageMedia.id == media_id)
        .with_for_update()
    ).one_or_none()
    if media is None:
        raise MediaNotFoundError
    if media.state is MediaState.DELETED:
        return media
    if media.message_id is not None and media.direction is MessageDirection.OUTBOUND:
        message = session.get(Message, media.message_id)
        if message is not None and message.processing_state in _SEND_PENDING:
            raise MediaNotAvailableError(details={"reason": "message_not_sent_yet"})
    media.state = MediaState.DELETED
    media.deleted_at = utcnow()
    record_audit(
        session,
        actor=actor,
        action="messaging.media_deleted",
        organization_id=organization_id,
        entity_type="message_media",
        entity_id=media.id,
        summary={"kind": media.kind.value, "message_id": str(media.message_id or "")},
    )
    session.commit()
    storage.delete(media.storage_key)  # after the commit: a failure leaves an orphan, not a lie
    return media


# --- sweeper -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MediaSweepResult:
    redispatch: list[tuple[UUID, UUID]]  # (organization_id, media_id) still to fetch
    to_delete: list[str]  # storage keys of files given up on or never used


def sweep_media(session: Session, settings: Settings, *, limit: int = 500) -> MediaSweepResult:
    """Platform job: restart downloads a lost worker left behind, and clean up uploads that
    never finished or were never sent. Deleting objects is left to the caller (after commit)."""
    now = utcnow()
    stale = now - timedelta(seconds=settings.media_stale_after_seconds)
    unused = now - timedelta(seconds=settings.media_unattached_ttl_seconds)
    with platform_scope(session):
        failed_uploads = session.execute(
            update(MessageMedia)
            .where(MessageMedia.state == MediaState.UPLOADED, MessageMedia.updated_at < stale)
            .values(state=MediaState.FAILED, error_code="upload_incomplete")
            .returning(MessageMedia.storage_key)
        ).scalars()
        to_delete = list(failed_uploads)
        never_used = session.execute(
            update(MessageMedia)
            .where(
                MessageMedia.state == MediaState.AVAILABLE,
                MessageMedia.direction == MessageDirection.OUTBOUND,
                MessageMedia.message_id.is_(None),
                MessageMedia.created_at < unused,
            )
            .values(state=MediaState.DELETED, deleted_at=now, error_code="never_sent")
            .returning(MessageMedia.storage_key)
        ).scalars()
        to_delete += list(never_used)
        redispatch = session.execute(
            select(MessageMedia.organization_id, MessageMedia.id)
            .where(MessageMedia.state == MediaState.PROCESSING, MessageMedia.updated_at < stale)
            .order_by(MessageMedia.updated_at)
            .limit(limit)
        ).all()
    session.commit()
    if to_delete:
        logger.info("messaging.media_swept", deleted=len(to_delete))
    return MediaSweepResult(
        redispatch=[(row[0], row[1]) for row in redispatch], to_delete=to_delete
    )
