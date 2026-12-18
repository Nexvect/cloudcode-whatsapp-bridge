"""Prometheus scrape endpoint (``GET /metrics``).

Off unless ``METRICS_TOKEN`` is set; then the scraper must send ``Authorization: Bearer <token>``.
It answers 404 rather than 401 when off or when the token is wrong, so it does not advertise
itself. The numbers are counts and ages only: no organization names, phone numbers or content.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Header, Response, status

from app.infrastructure.redis import get_redis
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.modules.operations import render_metrics

router = APIRouter(tags=["health"])


@router.get("/metrics", include_in_schema=False)
def metrics(
    session: DbSession,
    settings: AppSettings,
    authorization: str | None = Header(default=None),
) -> Response:
    expected = settings.metrics_token.get_secret_value() if settings.metrics_token else ""
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not expected or not secrets.compare_digest(supplied.encode(), expected.encode()):
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    body = render_metrics(session, get_redis())
    return Response(content=body, media_type="text/plain; version=0.0.4; charset=utf-8")
