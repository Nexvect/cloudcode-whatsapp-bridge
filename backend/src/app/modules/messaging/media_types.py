"""Which files we accept, and how we check them (spec: size/type allowlist). Pure: no I/O.

The allowlist follows the types WhatsApp itself supports for each kind of media message. A
file must pass THREE checks:

1. its declared type (from the uploader, or from Meta) is on the list for its kind;
2. its first bytes look like that type (a "magic number" check), so a web page or a program
   renamed ``photo.jpg`` is refused;
3. its size is within the kind's limit (``Settings.media_max_*_bytes``).

Only types from this list are ever stored or served, so nothing we hand out can be rendered as
HTML or script by a browser.
"""

from __future__ import annotations

import codecs
import re
import unicodedata
from collections.abc import Callable

from app.core.config import Settings
from app.modules.messaging.models import MediaKind

HEAD_BYTES = 4096  # how much of a file the checks look at

_OOXML = "application/vnd.openxmlformats-officedocument"


def _starts(prefix: bytes) -> Callable[[bytes], bool]:
    return lambda head: head.startswith(prefix)


def _is_webp(head: bytes) -> bool:
    return head[:4] == b"RIFF" and head[8:12] == b"WEBP"


def _is_iso_media(head: bytes) -> bool:
    """MP4, M4A and 3GP files all start with a box of type ``ftyp`` at offset 4."""
    return head[4:8] == b"ftyp"


def _is_3gp(head: bytes) -> bool:
    return _is_iso_media(head) and head[8:10] == b"3g"


def _is_mpeg_audio(head: bytes) -> bool:
    frame_sync = len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0  # noqa: PLR2004
    return head.startswith(b"ID3") or frame_sync


def _is_aac(head: bytes) -> bool:
    adts = len(head) > 1 and head[0] == 0xFF and head[1] & 0xF6 == 0xF0  # noqa: PLR2004
    return adts or head.startswith(b"ADIF")


def _is_pdf(head: bytes) -> bool:
    return b"%PDF-" in head[:1024]  # the PDF spec allows a little junk before the header


def _is_plain_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head, final=False)
    except UnicodeDecodeError:
        return False
    return True


_is_ole = _starts(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")  # old Office: .doc .xls .ppt
_is_zip = _starts(b"PK\x03\x04")  # new Office: .docx .xlsx .pptx

ALLOWED: dict[MediaKind, dict[str, Callable[[bytes], bool]]] = {
    MediaKind.IMAGE: {
        "image/jpeg": _starts(b"\xff\xd8\xff"),
        "image/png": _starts(b"\x89PNG\r\n\x1a\n"),
    },
    MediaKind.STICKER: {"image/webp": _is_webp},
    MediaKind.AUDIO: {
        "audio/aac": _is_aac,
        "audio/amr": _starts(b"#!AMR"),
        "audio/mpeg": _is_mpeg_audio,
        "audio/mp4": _is_iso_media,
        "audio/ogg": _starts(b"OggS"),  # WhatsApp voice notes: Ogg with the Opus codec
    },
    MediaKind.VIDEO: {
        "video/mp4": _is_iso_media,
        "video/3gpp": _is_3gp,
    },
    MediaKind.DOCUMENT: {
        "application/pdf": _is_pdf,
        "text/plain": _is_plain_text,
        "application/msword": _is_ole,
        "application/vnd.ms-excel": _is_ole,
        "application/vnd.ms-powerpoint": _is_ole,
        f"{_OOXML}.wordprocessingml.document": _is_zip,
        f"{_OOXML}.spreadsheetml.sheet": _is_zip,
        f"{_OOXML}.presentationml.presentation": _is_zip,
    },
}

# Kinds an agent may upload and send. Stickers are only received.
SENDABLE_KINDS = frozenset({MediaKind.IMAGE, MediaKind.AUDIO, MediaKind.VIDEO, MediaKind.DOCUMENT})
# WhatsApp shows a caption under these kinds only.
CAPTION_KINDS = frozenset({MediaKind.IMAGE, MediaKind.VIDEO, MediaKind.DOCUMENT})

_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "audio/aac": "aac",
    "audio/amr": "amr",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/ogg": "ogg",
    "video/mp4": "mp4",
    "video/3gpp": "3gp",
    "application/pdf": "pdf",
    "text/plain": "txt",
    "application/msword": "doc",
    "application/vnd.ms-excel": "xls",
    "application/vnd.ms-powerpoint": "ppt",
    f"{_OOXML}.wordprocessingml.document": "docx",
    f"{_OOXML}.spreadsheetml.sheet": "xlsx",
    f"{_OOXML}.presentationml.presentation": "pptx",
}


class MediaRejected(Exception):  # noqa: N818  # a verdict, not an error the API raises as is
    """The file broke a rule. ``reason`` is a stable, user-safe code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def normalize_mime(value: str | None) -> str:
    """``"audio/ogg; codecs=opus"`` → ``"audio/ogg"``."""
    return (value or "").split(";", 1)[0].strip().lower()


def kind_for_upload(mime: str) -> MediaKind:
    """The kind an uploaded file is sent as, from its declared type."""
    mime = normalize_mime(mime)
    for kind in SENDABLE_KINDS:
        if mime in ALLOWED[kind]:
            return kind
    raise MediaRejected("type_not_allowed")


def max_bytes(settings: Settings, kind: MediaKind) -> int:
    return {
        MediaKind.IMAGE: settings.media_max_image_bytes,
        MediaKind.AUDIO: settings.media_max_audio_bytes,
        MediaKind.VIDEO: settings.media_max_video_bytes,
        MediaKind.DOCUMENT: settings.media_max_document_bytes,
        MediaKind.STICKER: settings.media_max_sticker_bytes,
    }[kind]


def check_content(kind: MediaKind, declared_mime: str | None, head: bytes) -> str:
    """Return the normalized type if the declared type is allowed for ``kind`` AND the file's
    first bytes match it. Raises ``MediaRejected`` otherwise."""
    mime = normalize_mime(declared_mime)
    checker = ALLOWED[kind].get(mime)
    if checker is None:
        raise MediaRejected("type_not_allowed")
    if not head or not checker(head):
        raise MediaRejected("content_does_not_match_type")
    return mime


_UNSAFE_FILENAME = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|]+")
_MAX_FILENAME = 200


def safe_filename(name: str | None, *, mime: str, fallback_stem: str) -> str:
    """A file name that is safe in a download header and on any file system. Directory parts
    are dropped, odd characters replaced, length capped; the extension matches the real type."""
    extension = _EXTENSIONS.get(mime, "bin")
    stem = ""
    if name:
        base = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
        base = _UNSAFE_FILENAME.sub("_", base).strip(" .")
        stem = base.rsplit(".", 1)[0] if "." in base else base
    stem = stem[: _MAX_FILENAME - len(extension) - 1] or fallback_stem
    return f"{stem}.{extension}"
