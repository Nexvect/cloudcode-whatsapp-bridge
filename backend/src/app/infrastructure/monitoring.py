"""Optional error monitoring.

When ``ERROR_MONITORING_DSN`` is set and the ``sentry_sdk`` package is installed, unhandled
errors from the API and the workers are reported to that Sentry-compatible service. The package
is not a dependency of this project: install it in your image if you want this. Personal data is
never sent (``send_default_pii=False``) and request bodies are not attached.
"""

from __future__ import annotations

import importlib
import importlib.util

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def init_error_monitoring(settings: Settings, *, component: str) -> bool:
    """Start error reporting if configured. Returns whether it started."""
    if settings.error_monitoring_dsn is None:
        return False
    if importlib.util.find_spec("sentry_sdk") is None:
        logger.warning("monitoring.sentry_sdk_missing", component=component)
        return False
    sentry_sdk = importlib.import_module("sentry_sdk")
    sentry_sdk.init(
        dsn=settings.error_monitoring_dsn.get_secret_value(),
        environment=settings.app_env.value,
        release=settings.app_version,
        send_default_pii=False,
        max_request_body_size="never",
        server_name=component,
    )
    logger.info("monitoring.started", component=component)
    return True
