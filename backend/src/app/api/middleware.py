"""HTTP middleware: request IDs, access logging, security headers.

Written as plain ASGI middleware (not ``BaseHTTPMiddleware``) so it adds little overhead and
works correctly with streaming responses.
"""

from __future__ import annotations

import time
from typing import ClassVar

import structlog
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.context import generate_request_id, is_valid_request_id
from app.core.logging import get_logger

REQUEST_ID_HEADER = "X-Request-ID"
access_logger = get_logger("app.access")


class RequestContextMiddleware:
    """Gives every request an ID, binds it to the logging context, echoes it in the response,
    and writes one access log line per request (method, path, status, duration)."""

    def __init__(self, app: ASGIApp, *, trust_inbound_request_id: bool = True) -> None:
        self.app = app
        self.trust_inbound_request_id = trust_inbound_request_id

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        inbound = (
            dict(scope["headers"]).get(REQUEST_ID_HEADER.lower().encode(), b"").decode("latin-1")
        )
        request_id = (
            inbound
            if self.trust_inbound_request_id and is_valid_request_id(inbound)
            else generate_request_id()
        )
        started = time.perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_request_id)
            finally:
                access_logger.info(
                    "http.request",
                    method=scope["method"],
                    path=scope["path"],  # path only: query strings may contain sensitive data
                    status_code=status_code,
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                )


class SecurityHeadersMiddleware:
    """Defensive HTTP headers for a JSON API (spec section 23.3)."""

    _API_HEADERS: ClassVar[dict[str, str]] = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Resource-Policy": "same-site",
        "Cache-Control": "no-store",
        # A JSON API never needs to load scripts, styles or frames.
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    }
    # Swagger UI pages load scripts, so they get everything except the strict CSP.
    _DOCS_PATHS: ClassVar[tuple[str, ...]] = ("/docs", "/redoc", "/openapi.json")

    def __init__(self, app: ASGIApp, *, enable_hsts: bool) -> None:
        self.app = app
        self.enable_hsts = enable_hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_docs = scope["path"].startswith(self._DOCS_PATHS)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._API_HEADERS.items():
                    if is_docs and name == "Content-Security-Policy":
                        continue
                    headers.setdefault(name, value)
                if self.enable_hsts:
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)
