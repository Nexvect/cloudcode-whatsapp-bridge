"""Health endpoints for load balancers, Docker and uptime monitors.

* ``/health/live``  - is the process up? (never touches dependencies; used to restart a hung app)
* ``/health/ready`` - can it serve traffic? (checks PostgreSQL and Redis)
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text

from app.core.logging import get_logger
from app.db.session import get_database
from app.infrastructure.redis import get_redis

logger = get_logger(__name__)
router = APIRouter(prefix="/health", tags=["health"])

CheckStatus = Literal["ok", "error"]


class LiveResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyResponse(BaseModel):
    status: CheckStatus
    checks: dict[str, CheckStatus]


@router.get("/live")
def live() -> LiveResponse:
    return LiveResponse()


@router.get("/ready", responses={503: {"model": ReadyResponse}})
def ready(response: Response) -> ReadyResponse:
    checks: dict[str, CheckStatus] = {"database": "ok", "redis": "ok"}
    try:
        with get_database().engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:  # any failure means "not ready"
        checks["database"] = "error"
        logger.warning("health.database_unavailable", error_type=type(exc).__name__)
    try:
        get_redis().ping()
    except Exception as exc:  # same: any failure means "not ready"
        checks["redis"] = "error"
        logger.warning("health.redis_unavailable", error_type=type(exc).__name__)

    overall: CheckStatus = "ok" if all(value == "ok" for value in checks.values()) else "error"
    if overall == "error":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(status=overall, checks=checks)
