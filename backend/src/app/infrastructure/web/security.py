"""Who is calling? (Placeholder until Work Package 2 adds real authentication.)

Until real login exists, every protected endpoint rejects requests, UNLESS the developer bypass
is switched on. The bypass:

* only works when ``APP_ENV`` is ``local`` or ``test`` (settings refuse to start otherwise), and
* acts as a platform admin, so the reference endpoints can be exercised during development.

Work Package 2 replaces ``get_current_principal`` with session/token authentication. Routes
already depend on ``CurrentPrincipal`` / ``PlatformAdmin``, so they will not need to change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationRequiredError, PermissionDeniedError


@dataclass(frozen=True, slots=True)
class Principal:
    subject: str
    is_platform_admin: bool


DEV_BYPASS_PRINCIPAL = Principal(subject="dev-bypass", is_platform_admin=True)


def get_current_principal(settings: Annotated[Settings, Depends(get_settings)]) -> Principal:
    if settings.auth_dev_bypass and settings.is_developer_environment:
        return DEV_BYPASS_PRINCIPAL
    raise AuthenticationRequiredError


def require_platform_admin(
    principal: Annotated[Principal, Depends(get_current_principal)],
) -> Principal:
    if not principal.is_platform_admin:
        raise PermissionDeniedError
    return principal


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
PlatformAdmin = Annotated[Principal, Depends(require_platform_admin)]
