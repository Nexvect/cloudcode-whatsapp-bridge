"""``/api/v1/webhooks/meta``: Meta's callback URL. Public: Meta authenticates by signature.

No session cookie, CSRF or Idempotency-Key applies here. The handler is ``async`` so it can
read the raw body (the signature covers the exact bytes); the database work runs in a thread.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool

from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.modules.webhooks.receiver import (
    SIGNATURE_HEADER,
    WebhookRejectedError,
    receive,
    verify_subscription,
)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get(
    "/meta", summary="Meta's webhook verification handshake", response_class=PlainTextResponse
)
def verify(
    settings: AppSettings,
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge", max_length=256)] = None,
) -> Response:
    try:
        answer = verify_subscription(settings, mode=mode, token=token, challenge=challenge)
    except WebhookRejectedError as exc:
        return PlainTextResponse("forbidden", status_code=exc.status_code)
    return PlainTextResponse(answer)


@router.post("/meta", summary="Receive Meta webhook events", response_class=PlainTextResponse)
async def receive_events(request: Request, settings: AppSettings, session: DbSession) -> Response:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > settings.meta_webhook_max_body_bytes:
        return PlainTextResponse("too large", status_code=413)
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > settings.meta_webhook_max_body_bytes:
            return PlainTextResponse("too large", status_code=413)
    try:
        await run_in_threadpool(
            receive, session, settings, body, request.headers.get(SIGNATURE_HEADER)
        )
    except WebhookRejectedError as exc:
        return PlainTextResponse(exc.reason, status_code=exc.status_code)
    return PlainTextResponse("ok")
