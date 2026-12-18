"""Who may call each API route: built from the routes' own dependencies (Phase 10).

Every route is one of:

* ``org:<permission>``: a member of the organization in the path whose role grants it
  (``require_org_access``), sometimes also platform staff with a named platform permission;
* ``platform:<permission>``: platform staff with that platform permission;
* ``signed-in``: any signed-in person, acting only on their own data;
* ``public``: no sign-in. Each public route must be listed in ``PUBLIC_ROUTES`` with the
  reason it is safe, otherwise the inventory test fails.

``docs/security/route-inventory.md`` is generated from this (``scripts/route_inventory.py``)
and a test fails when it is out of date, so a new route cannot appear without a reviewer
seeing who may call it.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts

# (method, path) -> why it needs no sign-in.
PUBLIC_ROUTES: dict[tuple[str, str], str] = {
    ("GET", "/health/live"): "liveness probe; says nothing",
    ("GET", "/health/ready"): "readiness probe; reports only up/down per dependency",
    ("GET", "/metrics"): "needs METRICS_TOKEN as a Bearer token; 404 otherwise",
    ("POST", "/api/v1/auth/login"): "sign-in; rate limited per IP and per email",
    ("POST", "/api/v1/auth/mfa/verify"): "needs the short-lived MFA token from login; rate limited",
    ("POST", "/api/v1/auth/refresh"): "needs the HttpOnly refresh cookie and the CSRF token",
    ("POST", "/api/v1/auth/logout"): "needs the CSRF token; ends only the cookie's session",
    ("POST", "/api/v1/auth/forgot-password"): "same answer for any email; rate limited",
    ("POST", "/api/v1/auth/reset-password"): "needs a single-use emailed token; rate limited",
    ("POST", "/api/v1/auth/accept-invitation"): "needs a single-use emailed token; rate limited",
    ("GET", "/api/v1/webhooks/meta"): "Meta's subscription check; needs the verify token",
    ("POST", "/api/v1/webhooks/meta"): "needs Meta's HMAC signature with the app secret",
    ("GET", "/api/v1/organizations/{organization_id}/inbox/stream"): (
        "needs a single-use stream ticket issued to a signed-in member"
    ),
}

# Writes that only need a ".read" permission, each reviewed: (method, path) -> why.
# Support access (read-only) never reaches these: it covers GET and HEAD only.
WRITES_ON_READ_PERMISSION: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/organizations/{organization_id}/automation/test"): (
        "tries the rules on a made-up message and changes nothing"
    ),
    ("PUT", "/api/v1/organizations/{organization_id}/notifications/preferences"): (
        "changes only the caller's own preferences"
    ),
    ("POST", "/api/v1/organizations/{organization_id}/notifications/read-all"): (
        "marks only the caller's own notifications"
    ),
    ("POST", "/api/v1/organizations/{organization_id}/notifications/{notification_id}/read"): (
        "marks only the caller's own notification"
    ),
    (
        "POST",
        "/api/v1/organizations/{organization_id}/whatsapp/messaging-accounts"
        "/{messaging_account_id}/templates/sync",
    ): "refreshes the local copy of templates Meta already has",
}


@dataclass(frozen=True)
class RouteAccess:
    method: str
    path: str
    access: str  # "org:<perm>", "platform:<perm>", "signed-in" or "public"
    also: str = ""  # a platform permission that also opens an org route


def _calls(dependant: Dependant) -> Iterator[Callable[..., Any]]:
    for sub in dependant.dependencies:
        if sub.call is not None:
            yield sub.call
        yield from _calls(sub)


def _closure(call: Callable[..., Any], factory: str) -> dict[str, Any] | None:
    if getattr(call, "__qualname__", "") != f"{factory}.<locals>.dependency":
        return None
    return dict(inspect.getclosurevars(call).nonlocals)


def classify(dependant: Dependant) -> tuple[str, str]:
    """Return (access, also) for one route's dependency tree."""
    signed_in = False
    for call in _calls(dependant):
        org = _closure(call, "require_org_access")
        if org is not None:
            also = org.get("platform_permission")
            return f"org:{org['permission']}", str(also) if also else ""
        platform = _closure(call, "require_platform_permission")
        if platform is not None:
            return f"platform:{platform['permission']}", ""
        if getattr(call, "__name__", "") == "get_current_principal":
            signed_in = True
    return ("signed-in" if signed_in else "public"), ""


def route_inventory(app: FastAPI) -> list[RouteAccess]:
    rows: list[RouteAccess] = []
    for context in iter_route_contexts(app.routes):
        dependant = getattr(context, "dependant", None)
        if dependant is None or not context.methods or context.path is None:
            continue  # not an API route (static mounts and the like)
        access, also = classify(dependant)
        for method in sorted(context.methods - {"HEAD", "OPTIONS"}):
            rows.append(RouteAccess(method, context.path, access, also))
    return sorted(rows, key=lambda row: (row.path, row.method))


def render_markdown(rows: list[RouteAccess]) -> str:
    lines = [
        "# API route inventory",
        "",
        "Generated by `backend/scripts/route_inventory.py`; do not edit by hand. A test fails",
        "when this file is out of date. `org:` routes answer 404 to people outside the",
        "organization; `platform:` routes answer 403 to people without the permission.",
        "",
        "| Method | Path | Who may call it |",
        "| --- | --- | --- |",
    ]
    for row in rows:
        who = f"`{row.access}`"
        if row.also:
            who += f", or platform `{row.also}`"
        if row.access == "public":
            who += f": {PUBLIC_ROUTES.get((row.method, row.path), 'NOT REVIEWED')}"
        lines.append(f"| {row.method} | `{row.path}` | {who} |")
    return "\n".join(lines) + "\n"
