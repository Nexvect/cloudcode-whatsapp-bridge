"""The ONE place that talks to Meta's Graph API.

Everything about the wire lives here: base URL, API version, timeouts, retries, how tokens are
attached, error translation, and logging. Services call typed methods such as
``list_phone_numbers(token, waba_id)`` and never build URLs themselves.

Security rules this file enforces:

* Tokens travel in the ``Authorization`` header, never in the URL. URLs end up in logs.
* Every call made with a customer token also sends ``appsecret_proof`` (an HMAC of the token
  with our App Secret). With "Require App Secret" on in the Meta app, a stolen token alone is
  then useless to an attacker who does not also have our App Secret.
* Logs record method, path and status, never query strings or bodies.

Retries: GET requests are retried here a couple of times on network errors, 429 and 5xx (with
backoff). Writes (POST/DELETE) are not retried here. Idempotent writes (subscribe, register,
sync requests) raise ``MetaTransientError`` and the Celery task, whose steps are idempotent,
retries the whole step later. A non-idempotent write (sending a message) whose answer is lost
raises ``MetaOutcomeUnknownError``, which nothing retries automatically.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import IO, Any

import httpx2 as httpx
import structlog

from app.core.config import Settings, get_settings
from app.infrastructure.meta.errors import (
    MediaTooLargeError,
    MetaApiError,
    MetaErrorKind,
    MetaNotConfiguredError,
    MetaOutcomeUnknownError,
    MetaTransientError,
    build_error,
)
from app.infrastructure.meta.graph_types import (
    MediaInfo,
    MessagingAccountInfo,
    PhoneNumberInfo,
    TemplateInfo,
    TokenGrant,
    TokenInfo,
)

logger = structlog.get_logger(__name__)

PHONE_NUMBER_FIELDS = (
    "id,display_phone_number,verified_name,status,quality_rating,platform_type,"
    "code_verification_status,name_status,messaging_limit_tier,throughput,is_on_biz_app"
)
MESSAGING_ACCOUNT_FIELDS = (
    "id,name,currency,timezone_id,message_template_namespace,owner_business_info"
)
TEMPLATE_FIELDS = "id,name,language,category,status,quality_score,components,parameter_format"
_GET_ATTEMPTS = 3
_NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
_MAX_PAGES = 100  # 100 pages x 100 items: a safety stop against a paging loop


@dataclass(frozen=True, slots=True)
class MetaAppCredentials:
    app_id: str
    app_secret: str

    @property
    def app_access_token(self) -> str:
        """Meta's "app token" format, used for ``debug_token``."""
        return f"{self.app_id}|{self.app_secret}"


class MetaGraphClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_version: str,
        credentials: MetaAppCredentials | None,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        retry_delay_seconds: float = 0.5,
        media_download_hosts: Iterable[str] = ("lookaside.fbsbx.com",),
    ) -> None:
        self._credentials = credentials
        self._media_hosts = frozenset(host.lower() for host in media_download_hosts)
        self._version = api_version
        self._retry_delay = retry_delay_seconds
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout_seconds, connect=5.0),
            transport=transport,
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )

    # --- plumbing -----------------------------------------------------------------------------

    @property
    def credentials(self) -> MetaAppCredentials:
        if self._credentials is None:
            raise MetaNotConfiguredError
        return self._credentials

    def _proof(self, token: str) -> str:
        return hmac.new(
            self.credentials.app_secret.encode(), token.encode(), hashlib.sha256
        ).hexdigest()

    def _request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
        files: dict[str, tuple[str, IO[bytes], str]] | None = None,
        idempotent: bool | None = None,
    ) -> Any:
        """``idempotent`` defaults to True for GET only. Pass True for a write that is safe to
        repeat; leave it for a write that is not (a lost answer then means "outcome unknown").
        """
        if idempotent is None:
            idempotent = method == "GET"
        query = dict(params or {})
        headers: dict[str, str] = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
            query["appsecret_proof"] = self._proof(token)
        url = f"/{self._version}/{path.lstrip('/')}"
        attempts = _GET_ATTEMPTS if method == "GET" else 1

        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            try:
                response = self._http.request(
                    method,
                    url,
                    params=query,
                    json=json,
                    data=data,
                    files=files,
                    headers=headers,
                )
            except httpx.TransportError as exc:  # DNS, connect, timeout, reset
                # Connect failures mean the request never left: safe to try again. Anything
                # later (read timeout, connection reset) means Meta MAY have processed it,
                # which only matters for a write that must not happen twice.
                error_class: type[MetaApiError] = (
                    MetaTransientError
                    if idempotent or isinstance(exc, _NOT_SENT_ERRORS)
                    else MetaOutcomeUnknownError
                )
                error = error_class(MetaErrorKind.TRANSIENT, meta_message=type(exc).__name__)
                status = None
            else:
                status = response.status_code
                body = _json_or_none(response)
                if response.is_success:
                    _log(method, path, status, started, attempt)
                    return body
                error = build_error(status, body)
            _log(method, path, status, started, attempt, error=error)
            if not isinstance(error, MetaTransientError) or attempt == attempts:
                raise error
            time.sleep(self._retry_delay * 2 ** (attempt - 1))
        raise AssertionError("unreachable")  # pragma: no cover

    def _paginate(
        self, path: str, *, token: str, params: dict[str, Any]
    ) -> Iterator[dict[str, Any]]:
        """Follow Graph cursors (``paging.cursors.after``) on OUR base URL.

        We do not follow ``paging.next`` URLs directly: a response must never be able to send
        our token to another host.
        """
        query = {**params, "limit": params.get("limit", 100)}
        for _ in range(_MAX_PAGES):
            body = self._request("GET", path, token=token, params=query) or {}
            yield from body.get("data") or []
            paging = body.get("paging") or {}
            after = (paging.get("cursors") or {}).get("after")
            if not paging.get("next") or not after:
                return
            query = {**query, "after": after}
        logger.warning("meta.paging_limit_reached", path=path)

    def close(self) -> None:
        self._http.close()

    # --- OAuth / tokens -----------------------------------------------------------------------

    def exchange_code(self, code: str) -> TokenGrant:
        """Embedded Signup returns a short-lived ``code``; trade it for a business token.

        Server to server, with our App Secret, which must never reach a browser.
        """
        body = self._request(
            "GET",
            "oauth/access_token",
            params={
                "client_id": self.credentials.app_id,
                "client_secret": self.credentials.app_secret,
                "code": code,
            },
        )
        return TokenGrant.model_validate(body)

    def debug_token(self, token: str) -> TokenInfo:
        body = self._request(
            "GET",
            "debug_token",
            token=self.credentials.app_access_token,
            params={"input_token": token},
        )
        return TokenInfo.model_validate((body or {}).get("data") or {})

    # --- assets -------------------------------------------------------------------------------

    def get_messaging_account(self, token: str, waba_id: str) -> MessagingAccountInfo:
        body = self._request(
            "GET", waba_id, token=token, params={"fields": MESSAGING_ACCOUNT_FIELDS}
        )
        return MessagingAccountInfo.model_validate(body)

    def list_phone_numbers(self, token: str, waba_id: str) -> list[PhoneNumberInfo]:
        return [
            PhoneNumberInfo.model_validate(item)
            for item in self._paginate(
                f"{waba_id}/phone_numbers", token=token, params={"fields": PHONE_NUMBER_FIELDS}
            )
        ]

    def list_templates(self, token: str, waba_id: str) -> Iterator[TemplateInfo]:
        for item in self._paginate(
            f"{waba_id}/message_templates", token=token, params={"fields": TEMPLATE_FIELDS}
        ):
            yield TemplateInfo.model_validate(item)

    # --- webhooks subscription ----------------------------------------------------------------

    def subscribe_app(self, token: str, waba_id: str) -> None:
        """Ask Meta to send this WABA's webhooks to our app (the URL is set in the app)."""
        body = self._request("POST", f"{waba_id}/subscribed_apps", token=token, idempotent=True)
        if not (body or {}).get("success", False):
            raise MetaApiError(MetaErrorKind.UNKNOWN, meta_message="subscribe returned no success")

    def subscribed_app_ids(self, token: str, waba_id: str) -> set[str]:
        body = self._request("GET", f"{waba_id}/subscribed_apps", token=token) or {}
        ids: set[str] = set()
        for item in body.get("data") or []:
            app = item.get("whatsapp_business_api_data") or item
            if app.get("id") is not None:
                ids.add(str(app["id"]))
        return ids

    def unsubscribe_app(self, token: str, waba_id: str) -> None:
        self._request("DELETE", f"{waba_id}/subscribed_apps", token=token, idempotent=True)

    # --- phone numbers ------------------------------------------------------------------------

    def register_phone_number(self, token: str, phone_number_id: str, pin: str) -> None:
        """Standard (non-Coexistence) numbers must be registered for Cloud API use.

        ``pin`` becomes the number's two-step verification PIN.
        """
        self._request(
            "POST",
            f"{phone_number_id}/register",
            token=token,
            json={"messaging_product": "whatsapp", "pin": pin},
            idempotent=True,
        )

    def start_coexistence_sync(self, token: str, phone_number_id: str, sync_type: str) -> None:
        """Coexistence: ask Meta to start sending contacts/app state (``smb_app_state_sync``)
        or chat history (``history``) for a number that also uses the WhatsApp Business App.
        """
        self._request(
            "POST",
            f"{phone_number_id}/smb_app_data",
            token=token,
            json={"messaging_product": "whatsapp", "sync_type": sync_type},
            idempotent=True,
        )

    # --- messages -----------------------------------------------------------------------------

    def send_message(self, token: str, phone_number_id: str, payload: dict[str, Any]) -> str:
        """Send one message; return Meta's message ID (``wamid``).

        ``payload`` is the message body without ``messaging_product`` (added here). Raises
        ``MetaOutcomeUnknownError`` when the request may have been delivered: never resend
        blindly after that.
        """
        body = self._request(
            "POST",
            f"{phone_number_id}/messages",
            token=token,
            json={"messaging_product": "whatsapp", **payload},
            idempotent=False,
        )
        messages = (body or {}).get("messages") if isinstance(body, dict) else None
        wamid = messages[0].get("id") if isinstance(messages, list) and messages else None
        if not isinstance(wamid, str) or not wamid:
            # Meta said OK but gave no ID: we cannot tell what happened to the message.
            raise MetaOutcomeUnknownError(
                MetaErrorKind.UNKNOWN, meta_message="send response had no message id"
            )
        return wamid

    # --- media --------------------------------------------------------------------------------

    def get_media(self, token: str, media_id: str, *, phone_number_id: str) -> MediaInfo:
        """Where to fetch a received file. ``phone_number_id`` makes Meta check that the file
        really was sent to that number, so one number cannot read another's media."""
        body = self._request(
            "GET", media_id, token=token, params={"phone_number_id": phone_number_id}
        )
        return MediaInfo.model_validate(body)

    def download_media(self, token: str, url: str, sink: IO[bytes], *, max_bytes: int) -> int:
        """Stream a file from the short-lived URL ``get_media`` gave into ``sink``.

        The URL comes from a Meta response, so before our token goes anywhere we check that it
        is https on one of Meta's download hosts (``META_MEDIA_DOWNLOAD_HOSTS``). Redirects are
        not followed for the same reason. Stops, and raises ``MediaTooLargeError``, as soon as
        more than ``max_bytes`` arrive, whatever ``Content-Length`` claimed.
        Returns the number of bytes written.
        """
        target = httpx.URL(url)
        if target.scheme != "https" or (target.host or "").lower() not in self._media_hosts:
            raise MetaApiError(MetaErrorKind.INVALID, meta_message="media url host not allowed")
        started = time.perf_counter()
        try:
            with self._http.stream(
                "GET", target, headers={"Authorization": f"Bearer {token}"}
            ) as response:
                if not response.is_success:
                    response.read()
                    error = build_error(response.status_code, _json_or_none(response))
                    if response.status_code in {404, 410}:
                        # The link expired before we used it: a fresh one fixes that.
                        error = MetaTransientError(
                            MetaErrorKind.TRANSIENT,
                            http_status=response.status_code,
                            meta_message="media url expired",
                        )
                    _log("GET", "media-download", response.status_code, started, 1, error=error)
                    raise error
                declared = response.headers.get("Content-Length")
                if declared is not None and declared.isdigit() and int(declared) > max_bytes:
                    raise MediaTooLargeError(max_bytes)
                written = 0
                for chunk in response.iter_bytes(64 * 1024):
                    written += len(chunk)
                    if written > max_bytes:
                        raise MediaTooLargeError(max_bytes)
                    sink.write(chunk)
        except httpx.TransportError as exc:
            error = MetaTransientError(MetaErrorKind.TRANSIENT, meta_message=type(exc).__name__)
            _log("GET", "media-download", None, started, 1, error=error)
            raise error from exc
        _log("GET", "media-download", 200, started, 1)
        return written

    def upload_media(
        self,
        token: str,
        phone_number_id: str,
        file: IO[bytes],
        *,
        mime_type: str,
        filename: str,
    ) -> str:
        """Give Meta a copy of a file to send; return Meta's media ID.

        Safe to repeat: a lost answer leaves at most an unused copy at Meta, which Meta deletes
        after 30 days. So the caller may retry, and nothing is sent to a customer here.
        """
        body = self._request(
            "POST",
            f"{phone_number_id}/media",
            token=token,
            data={"messaging_product": "whatsapp", "type": mime_type},
            files={"file": (filename, file, mime_type)},
            idempotent=True,
        )
        media_id = (body or {}).get("id") if isinstance(body, dict) else None
        if media_id is None or str(media_id) == "":
            raise MetaTransientError(MetaErrorKind.UNKNOWN, meta_message="upload gave no media id")
        return str(media_id)


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _log(
    method: str,
    path: str,
    status: int | None,
    started: float,
    attempt: int,
    *,
    error: MetaApiError | None = None,
) -> None:
    # Only the first path segment + shape: never query strings (codes, proofs) or bodies.
    fields: dict[str, Any] = {
        "method": method,
        "path": path,
        "status": status,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "attempt": attempt,
    }
    if error is None:
        logger.info("meta.request", **fields)
    else:
        logger.warning("meta.request_failed", **fields, **error.diagnostic)


def build_meta_client(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> MetaGraphClient:
    credentials = None
    if settings.meta_app_id and settings.meta_app_secret:
        credentials = MetaAppCredentials(
            settings.meta_app_id, settings.meta_app_secret.get_secret_value()
        )
    if transport is None and settings.meta_client_mode == "fake":
        from app.infrastructure.meta.fake import FakeMeta  # noqa: PLC0415  # dev/test only

        fake = FakeMeta(app_id=settings.meta_app_id or FakeMeta.APP_ID)
        transport = fake.transport()
        credentials = credentials or MetaAppCredentials(fake.app_id, FakeMeta.APP_SECRET)
    return MetaGraphClient(
        base_url=settings.meta_graph_base_url,
        api_version=settings.meta_graph_api_version,
        credentials=credentials,
        timeout_seconds=settings.meta_http_timeout_seconds,
        transport=transport,
        media_download_hosts=settings.meta_media_download_hosts,
    )


@lru_cache
def get_meta_client() -> MetaGraphClient:
    return build_meta_client(get_settings())
