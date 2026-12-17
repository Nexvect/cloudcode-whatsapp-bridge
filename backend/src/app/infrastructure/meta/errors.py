"""Meta Graph API errors, translated into a few kinds our code can act on.

Meta returns errors like ``{"error": {"code": 190, "error_subcode": 463, "message": "...",
"fbtrace_id": "..."}}``. Callers must not parse that themselves; they get a ``MetaApiError``
with a ``MetaErrorKind``:

    AUTH          the token is invalid, expired or revoked  -> reconnect (ACTION_REQUIRED)
    PERMISSION    the token lacks a permission/asset grant  -> reconnect with more access
    RATE_LIMITED  slow down                                  -> retry later
    TRANSIENT     Meta or the network hiccupped              -> retry later
    INVALID       our request was wrong                      -> a bug or bad input: do NOT retry
    UNKNOWN       anything else                              -> do not retry blindly

Meta's raw message is kept for internal diagnostics only. Users see ``user_message``, because
raw Graph errors can contain IDs and wording meant for developers (spec section 10.6).

Code lists are based on Meta's published error-code reference. Meta adds codes over time, so
anything unknown falls into UNKNOWN rather than being guessed.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from app.core.errors import AppError, ErrorKind, TransientError


class MetaErrorKind(StrEnum):
    AUTH = "auth"
    PERMISSION = "permission"
    RATE_LIMITED = "rate_limited"
    TRANSIENT = "transient"
    INVALID = "invalid"
    UNKNOWN = "unknown"


_AUTH_CODES = frozenset({102, 190, 463, 467})
_PERMISSION_CODES = frozenset({3, 10, *range(200, 300)})
_RATE_LIMIT_CODES = frozenset({4, 17, 32, 613, 80007, 130429, 131048, 131056})
_TRANSIENT_CODES = frozenset({1, 2, 131000, 131016})
_INVALID_CODES = frozenset({100, 131008, 131009})

USER_MESSAGES: dict[MetaErrorKind, str] = {
    MetaErrorKind.AUTH: "Meta no longer accepts this connection. Reconnect the WhatsApp account.",
    MetaErrorKind.PERMISSION: (
        "This connection is missing a Meta permission or access to an account. Reconnect and "
        "grant access to all the WhatsApp accounts you want to use."
    ),
    MetaErrorKind.RATE_LIMITED: "Meta asked us to slow down. We will retry automatically.",
    MetaErrorKind.TRANSIENT: "Meta is temporarily unavailable. We will retry automatically.",
    MetaErrorKind.INVALID: "Meta rejected the request. Our team has been notified.",
    MetaErrorKind.UNKNOWN: "Meta returned an unexpected error. Our team has been notified.",
}


_BY_CODE: tuple[tuple[frozenset[int], MetaErrorKind], ...] = (
    (_AUTH_CODES, MetaErrorKind.AUTH),
    (_PERMISSION_CODES, MetaErrorKind.PERMISSION),
    (_RATE_LIMIT_CODES, MetaErrorKind.RATE_LIMITED),
    (_TRANSIENT_CODES, MetaErrorKind.TRANSIENT),
    (_INVALID_CODES, MetaErrorKind.INVALID),
)
_BY_HTTP_STATUS = {
    401: MetaErrorKind.AUTH,
    403: MetaErrorKind.PERMISSION,
    429: MetaErrorKind.RATE_LIMITED,
}


def classify(http_status: int, meta_code: int | None) -> MetaErrorKind:
    """Meta's error code wins; the HTTP status is the fallback."""
    for codes, kind in _BY_CODE:
        if meta_code in codes:
            return kind
    if http_status >= 500:  # noqa: PLR2004
        return MetaErrorKind.TRANSIENT
    return _BY_HTTP_STATUS.get(http_status, MetaErrorKind.UNKNOWN)


class MetaApiError(AppError):
    """A call to Meta failed. ``message`` is user-safe; ``diagnostic`` is for logs/support."""

    kind = ErrorKind.UNAVAILABLE
    code = "META_API_ERROR"

    def __init__(
        self,
        error_kind: MetaErrorKind,
        *,
        http_status: int | None = None,
        meta_code: int | None = None,
        meta_subcode: int | None = None,
        fbtrace_id: str | None = None,
        meta_message: str | None = None,
    ) -> None:
        super().__init__(USER_MESSAGES[error_kind], details={"meta_error_kind": error_kind.value})
        self.error_kind = error_kind
        self.http_status = http_status
        self.meta_code = meta_code
        self.meta_subcode = meta_subcode
        self.fbtrace_id = fbtrace_id
        self.meta_message = meta_message

    @property
    def diagnostic(self) -> dict[str, Any]:
        """Safe to store and log: Meta's error text never contains our tokens."""
        return {
            "kind": self.error_kind.value,
            "http_status": self.http_status,
            "meta_code": self.meta_code,
            "meta_subcode": self.meta_subcode,
            "fbtrace_id": self.fbtrace_id,
            "meta_message": (self.meta_message or "")[:500],
        }


class MetaTransientError(MetaApiError, TransientError):
    """Rate limits and temporary failures. Celery tasks retry these with backoff."""

    code = "META_TEMPORARILY_UNAVAILABLE"
    retryable = True


class MetaOutcomeUnknownError(MetaApiError):
    """A write may have reached Meta, but no answer came back (e.g. a read timeout on a send).

    Deliberately NOT a ``TransientError``: every Celery task auto-retries ``TransientError``,
    and retrying a send whose outcome is unknown could message the customer twice. The
    messaging service records UNKNOWN_OUTCOME instead, and only a person may decide to send
    again (spec section 10.6). Reads never raise this: a lost answer to a GET is just a
    ``MetaTransientError``, because asking again changes nothing.
    """

    code = "META_OUTCOME_UNKNOWN"
    retryable = False


class MetaNotConfiguredError(AppError):
    kind = ErrorKind.UNAVAILABLE
    code = "META_NOT_CONFIGURED"
    default_message = (
        "WhatsApp connections are not configured on this server yet. Contact the platform team."
    )


def build_error(
    http_status: int,
    body: Any,
) -> MetaApiError:
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    meta_code = error.get("code") if isinstance(error.get("code"), int) else None
    kind = classify(http_status, meta_code)
    cls = (
        MetaTransientError
        if kind in {MetaErrorKind.RATE_LIMITED, MetaErrorKind.TRANSIENT}
        else MetaApiError
    )
    subcode = error.get("error_subcode")
    trace = error.get("fbtrace_id")
    message = error.get("message")
    return cls(
        kind,
        http_status=http_status,
        meta_code=meta_code,
        meta_subcode=subcode if isinstance(subcode, int) else None,
        fbtrace_id=trace if isinstance(trace, str) else None,
        meta_message=message if isinstance(message, str) else None,
    )


class MediaTooLargeError(MetaApiError):
    """A file Meta offered is bigger than we accept. Raised before or while downloading it."""

    def __init__(self, limit_bytes: int) -> None:
        super().__init__(
            MetaErrorKind.INVALID, meta_message=f"media larger than {limit_bytes} bytes"
        )
        self.limit_bytes = limit_bytes
