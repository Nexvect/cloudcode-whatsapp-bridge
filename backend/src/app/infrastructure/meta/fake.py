"""A pretend Meta Graph API, for tests and for local development without a Meta app.

It plugs in UNDER the real client as an HTTP transport. The real ``MetaGraphClient`` builds real
requests (URLs, headers, ``appsecret_proof``) and this class answers them, so tests exercise
the same code that talks to Meta in production. Only the network is fake.

Embedded Signup codes choose a scenario: ``fake-<scenario>-<anything>``

    standard   one WABA, one unregistered number, 3 templates (on 2 pages)
    coex       same, but the number already uses the WhatsApp Business App (Coexistence)
    noscope    the token was not granted access to any WABA
    badcode    the code exchange fails (expired or reused code)

Media: ``add_media(content, mime_type)`` puts a file "on Meta" as if a customer had sent it and
returns its media ID. ``GET /{media-id}`` then answers with a download link on the fake
lookaside host, which serves the bytes to a valid token. ``POST /{phone}/media`` stores an
uploaded file the same way and returns its ID.

Enable it locally with ``META_CLIENT_MODE=fake``. Settings refuse it outside local/test.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from email.parser import BytesParser
from email.policy import HTTP
from typing import Any
from urllib.parse import parse_qs

import httpx2 as httpx

SCENARIOS = ("standard", "coex", "noscope", "badcode")
LOOKASIDE_HOST = "lookaside.fbsbx.com"


@dataclass
class FakeMediaFile:
    content: bytes
    mime_type: str
    sha256: str  # what Meta CLAIMS; tests can set a wrong one
    file_size: int  # what Meta CLAIMS
    filename: str | None = None
    phone_number_id: str | None = None  # the number it was sent to / uploaded by


@dataclass
class FakeMeta:
    APP_ID = "1000000000000001"
    APP_SECRET = "fake-app-secret"  # noqa: S105  # not a secret: the fake's fixed value

    app_id: str = APP_ID
    app_secret: str = APP_SECRET
    revoked_tokens: set[str] = field(default_factory=set)
    subscribed: set[str] = field(default_factory=set)
    registered: set[str] = field(default_factory=set)
    sync_requests: list[tuple[str, str]] = field(default_factory=list)
    fail_next: dict[str, tuple[int, int]] = field(default_factory=dict)  # path -> (status, code)
    calls: list[str] = field(default_factory=list)
    sent_messages: list[dict[str, Any]] = field(default_factory=list)
    # Test hooks for the dangerous cases: the next N sends are delivered but the answer is
    # lost (read timeout), or never leave (connection refused).
    timeout_after_send: int = 0
    refuse_connection: int = 0
    media: dict[str, FakeMediaFile] = field(default_factory=dict)
    expired_media_links: set[str] = field(default_factory=set)  # media IDs whose link is dead
    downloads: list[str] = field(default_factory=list)  # media IDs downloaded

    def add_media(
        self,
        content: bytes,
        mime_type: str,
        *,
        sha256: str | None = None,
        file_size: int | None = None,
        phone_number_id: str | None = None,
    ) -> str:
        """Put a file "on Meta", as a customer's message would. Returns its media ID."""
        media_id = f"{9_000_000_000_000 + len(self.media) + 1}"
        self.media[media_id] = FakeMediaFile(
            content=content,
            mime_type=mime_type,
            sha256=sha256 or hashlib.sha256(content).hexdigest(),
            file_size=len(content) if file_size is None else file_size,
            phone_number_id=phone_number_id,
        )
        return media_id

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    # --- deterministic assets from a token ----------------------------------------------------

    @staticmethod
    def _seed(text: str) -> str:
        return str(int(hashlib.sha256(text.encode()).hexdigest()[:12], 16)).zfill(15)[:15]

    @classmethod
    def token_for_code(cls, code: str) -> str:
        scenario = code.split("-")[1] if code.count("-") >= 2 else "standard"  # noqa: PLR2004
        return f"fake-token.{scenario}.{cls._seed(code)}"

    @staticmethod
    def waba_id(token: str) -> str:
        return "2" + token.rsplit(".", 1)[-1][1:]

    @staticmethod
    def phone_id(token: str) -> str:
        return "3" + token.rsplit(".", 1)[-1][1:]

    @staticmethod
    def business_id(token: str) -> str:
        return "4" + token.rsplit(".", 1)[-1][1:]

    @staticmethod
    def _scenario(token: str) -> str:
        parts = token.split(".")
        return parts[1] if len(parts) == 3 else "standard"  # noqa: PLR2004

    # --- HTTP ---------------------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911  # one per route
        if request.url.host == LOOKASIDE_HOST:
            return self._download(request)
        segments = request.url.path.strip("/").split("/")[1:]  # drop the version
        path = "/".join(segments)
        query = {key: values[0] for key, values in parse_qs(request.url.query.decode()).items()}
        self.calls.append(f"{request.method} {path}")
        if self.refuse_connection:
            self.refuse_connection -= 1
            raise httpx.ConnectError("connection refused", request=request)

        if path in self.fail_next:
            status, code = self.fail_next.pop(path)
            return _error(status, code, "injected failure")

        if path == "oauth/access_token":
            return self._exchange(query)
        if path == "debug_token":
            return self._debug(query)

        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if not token.startswith("fake-token.") or token in self.revoked_tokens:
            return _error(401, 190, "Error validating access token")
        expected = hmac.new(self.app_secret.encode(), token.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(query.get("appsecret_proof", ""), expected):
            return _error(400, 100, "Invalid appsecret_proof")
        return self._asset_call(request, segments, token, query)

    def _exchange(self, query: dict[str, str]) -> httpx.Response:
        code = query.get("code", "")
        if query.get("client_secret") != self.app_secret or query.get("client_id") != self.app_id:
            return _error(400, 1, "Invalid client")
        if not code.startswith("fake-") or "badcode" in code:
            return _error(400, 100, "This authorization code has expired")
        return httpx.Response(
            200, json={"access_token": self.token_for_code(code), "token_type": "bearer"}
        )

    def _debug(self, query: dict[str, str]) -> httpx.Response:
        token = query.get("input_token", "")
        valid = token.startswith("fake-token.") and token not in self.revoked_tokens
        scopes = ["whatsapp_business_management", "whatsapp_business_messaging"]
        targets = [] if self._scenario(token) == "noscope" else [self.waba_id(token)]
        return httpx.Response(
            200,
            json={
                "data": {
                    "app_id": self.app_id,
                    "type": "SYSTEM_USER",
                    "is_valid": valid,
                    "expires_at": 0,
                    "scopes": scopes if valid else [],
                    "granular_scopes": [{"scope": scope, "target_ids": targets} for scope in scopes]
                    if valid
                    else [],
                }
            },
        )

    def _asset_call(  # noqa: PLR0911  # one branch per fake endpoint
        self, request: httpx.Request, segments: list[str], token: str, query: dict[str, str]
    ) -> httpx.Response:
        waba, phone = self.waba_id(token), self.phone_id(token)
        method = request.method
        if segments == [waba] and method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": waba,
                    "name": "Fake Shoes WABA",
                    "currency": "USD",
                    "timezone_id": "71",
                    "message_template_namespace": "fake_namespace",
                    "owner_business_info": {"id": self.business_id(token), "name": "Fake Shoes"},
                },
            )
        if segments == [waba, "phone_numbers"]:
            coex = self._scenario(token) == "coex"
            registered = coex or phone in self.registered
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": phone,
                            "display_phone_number": "+92 300 0000000",
                            "verified_name": "Fake Shoes",
                            "status": "CONNECTED" if registered else "PENDING",
                            "quality_rating": "GREEN",
                            "platform_type": "CLOUD_API" if registered else "NOT_APPLICABLE",
                            "code_verification_status": "VERIFIED",
                            "is_on_biz_app": coex,
                        }
                    ]
                },
            )
        if segments == [waba, "subscribed_apps"]:
            if method == "POST":
                self.subscribed.add(waba)
                return httpx.Response(200, json={"success": True})
            if method == "DELETE":
                self.subscribed.discard(waba)
                return httpx.Response(200, json={"success": True})
            data = (
                [{"whatsapp_business_api_data": {"id": self.app_id, "name": "CloudCode"}}]
                if waba in self.subscribed
                else []
            )
            return httpx.Response(200, json={"data": data})
        if segments == [waba, "message_templates"]:
            return self._templates(query)
        if segments == [phone, "register"] and method == "POST":
            body = json.loads(request.content or b"{}")
            if not str(body.get("pin", "")).isdigit() or len(str(body["pin"])) != 6:  # noqa: PLR2004
                return _error(400, 100, "PIN must be 6 digits")
            self.registered.add(phone)
            return httpx.Response(200, json={"success": True})
        if segments == [phone, "messages"] and method == "POST":
            return self._send(request, phone)
        if segments == [phone, "media"] and method == "POST":
            return self._upload(request, phone)
        if len(segments) == 1 and segments[0] in self.media and method == "GET":
            return self._media_info(segments[0], query)
        if segments == [phone, "smb_app_data"] and method == "POST":
            body = json.loads(request.content or b"{}")
            self.sync_requests.append((phone, str(body.get("sync_type"))))
            return httpx.Response(200, json={"success": True})
        # Unknown object, or an asset this token was not granted: what Meta says too.
        return _error(400, 100, "Unsupported request or missing permissions")

    def _send(self, request: httpx.Request, phone: str) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if body.get("messaging_product") != "whatsapp" or not body.get("to"):
            return _error(400, 100, "Invalid parameter")
        wamid = f"wamid.FAKE{len(self.sent_messages) + 1:06d}{phone[-4:]}"
        self.sent_messages.append({"wamid": wamid, "from_phone_id": phone, **body})
        if self.timeout_after_send:
            self.timeout_after_send -= 1
            raise httpx.ReadTimeout("timed out after the request was sent", request=request)
        return httpx.Response(
            200,
            json={
                "messaging_product": "whatsapp",
                "contacts": [{"input": body["to"], "wa_id": body["to"]}],
                "messages": [{"id": wamid}],
            },
        )

    def _media_info(self, media_id: str, query: dict[str, str]) -> httpx.Response:
        item = self.media[media_id]
        wanted = query.get("phone_number_id")
        if item.phone_number_id is not None and wanted not in {None, item.phone_number_id}:
            return _error(400, 100, "Unsupported request or missing permissions")
        return httpx.Response(
            200,
            json={
                "messaging_product": "whatsapp",
                "id": media_id,
                "url": f"https://{LOOKASIDE_HOST}/whatsapp_business/attachments/?mid={media_id}",
                "mime_type": item.mime_type,
                "sha256": item.sha256,
                "file_size": item.file_size,
            },
        )

    def _download(self, request: httpx.Request) -> httpx.Response:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if not token.startswith("fake-token.") or token in self.revoked_tokens:
            return _error(401, 190, "Error validating access token")
        media_id = parse_qs(request.url.query.decode()).get("mid", [""])[0]
        item = self.media.get(media_id)
        if item is None or media_id in self.expired_media_links:
            return httpx.Response(404, text="URL signature expired")
        self.downloads.append(media_id)
        return httpx.Response(200, content=item.content, headers={"Content-Type": item.mime_type})

    def _upload(self, request: httpx.Request, phone: str) -> httpx.Response:
        header = f"Content-Type: {request.headers.get('Content-Type', '')}\r\n\r\n".encode()
        message = BytesParser(policy=HTTP).parsebytes(header + request.content)
        fields: dict[str, Any] = {}
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            fields[str(name)] = part
        file_part = fields.get("file")
        mime = fields["type"].get_content() if "type" in fields else ""
        product = fields["messaging_product"].get_content() if "messaging_product" in fields else ""
        if product != "whatsapp" or file_part is None or not mime:
            return _error(400, 100, "Invalid parameter")
        content = file_part.get_payload(decode=True) or b""
        media_id = self.add_media(content, str(mime).strip(), phone_number_id=phone)
        self.media[media_id].filename = file_part.get_filename()
        return httpx.Response(200, json={"id": media_id})

    @staticmethod
    def _templates(query: dict[str, str]) -> httpx.Response:
        def template(n: int, name: str, status: str, category: str) -> dict[str, Any]:
            return {
                "id": f"9{n:014d}",
                "name": name,
                "language": "en_US",
                "category": category,
                "status": status,
                "parameter_format": "POSITIONAL",
                "quality_score": {"score": "GREEN"},
                "components": [{"type": "BODY", "text": f"Hello {{{{1}}}}, this is {name}."}],
            }

        if query.get("after") != "page2":
            return httpx.Response(
                200,
                json={
                    "data": [
                        template(1, "order_update", "APPROVED", "UTILITY"),
                        template(2, "spring_sale", "APPROVED", "MARKETING"),
                    ],
                    "paging": {"cursors": {"after": "page2"}, "next": "https://graph.example/n"},
                },
            )
        return httpx.Response(
            200, json={"data": [template(3, "new_arrivals", "PENDING", "MARKETING")]}
        )


def _error(status: int, code: int, message: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "error": {
                "message": message,
                "type": "OAuthException",
                "code": code,
                "fbtrace_id": "FakeTrace",
            }
        },
    )
