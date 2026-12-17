"""Meta Graph API adapter: typed client, error kinds, and a fake for tests/local development."""

from app.infrastructure.meta.client import (
    MetaAppCredentials,
    MetaGraphClient,
    build_meta_client,
    get_meta_client,
)
from app.infrastructure.meta.errors import (
    MediaTooLargeError,
    MetaApiError,
    MetaErrorKind,
    MetaNotConfiguredError,
    MetaOutcomeUnknownError,
    MetaTransientError,
)
from app.infrastructure.meta.graph_types import (
    MediaInfo,
    MessagingAccountInfo,
    PhoneNumberInfo,
    TemplateInfo,
    TokenGrant,
    TokenInfo,
)

__all__ = [
    "MediaInfo",
    "MediaTooLargeError",
    "MessagingAccountInfo",
    "MetaApiError",
    "MetaAppCredentials",
    "MetaErrorKind",
    "MetaGraphClient",
    "MetaNotConfiguredError",
    "MetaOutcomeUnknownError",
    "MetaTransientError",
    "PhoneNumberInfo",
    "TemplateInfo",
    "TokenGrant",
    "TokenInfo",
    "build_meta_client",
    "get_meta_client",
]
