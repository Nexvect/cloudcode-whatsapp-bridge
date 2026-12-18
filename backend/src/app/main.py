"""Application factory: builds and wires the FastAPI app.

Run locally:  uvicorn app.main:create_app --factory --reload
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.exception_handlers import register_exception_handlers
from app.api.health import router as health_router
from app.api.metrics import router as metrics_router
from app.api.middleware import RequestContextMiddleware, SecurityHeadersMiddleware
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import get_database
from app.infrastructure.monitoring import init_error_monitoring

logger = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, json_output=settings.log_json)
    init_error_monitoring(settings, component="api")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info("app.startup", env=settings.app_env.value, version=settings.app_version)
        yield
        get_database().dispose()
        logger.info("app.shutdown")

    # Interactive API docs only in developer environments: no free map of the API in production.
    show_docs = settings.is_developer_environment
    app = FastAPI(
        title="CloudCode WhatsApp Bridge API",
        version=settings.app_version,
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )

    # Middleware runs outermost-last-added: request context wraps everything, so even errors
    # raised by other middleware get a request ID.
    if settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allowed_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Idempotency-Key",
                "X-CSRF-Token",
                "X-Request-ID",
            ],
            expose_headers=["X-Request-ID", "Idempotent-Replayed"],
        )
    app.add_middleware(SecurityHeadersMiddleware, enable_hsts=not show_docs)
    app.add_middleware(
        RequestContextMiddleware, trust_inbound_request_id=settings.trust_inbound_request_id
    )

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(metrics_router)
    app.include_router(api_v1_router)
    return app
