"""Every API route says who may call it, and a reviewer sees each new one (Phase 10).

The inventory is built from the routes' own dependencies (``app/api/inventory.py``).
"""

from __future__ import annotations

from pathlib import Path

from app.api.inventory import (
    PUBLIC_ROUTES,
    WRITES_ON_READ_PERMISSION,
    render_markdown,
    route_inventory,
)
from app.main import create_app

INVENTORY = Path(__file__).resolve().parents[3] / "docs" / "security" / "route-inventory.md"
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def test_every_public_route_was_reviewed() -> None:
    rows = route_inventory(create_app())
    public = {(row.method, row.path) for row in rows if row.access == "public"}
    assert public - PUBLIC_ROUTES.keys() == set(), "new public routes: add them with a reason"
    assert PUBLIC_ROUTES.keys() - public == set(), "PUBLIC_ROUTES lists routes that are gone"


def test_signed_in_only_routes_act_on_the_callers_own_data() -> None:
    signed_in = {row.path for row in route_inventory(create_app()) if row.access == "signed-in"}
    assert signed_in == {
        "/api/v1/me",
        "/api/v1/auth/mfa/setup",
        "/api/v1/auth/mfa/setup/confirm",
        "/api/v1/auth/mfa/disable",
    }


def test_writes_need_more_than_read_permission_unless_reviewed() -> None:
    rows = route_inventory(create_app())
    flagged = {
        (row.method, row.path)
        for row in rows
        if row.method in WRITE_METHODS and row.access.endswith(".read")
    }
    assert flagged == set(WRITES_ON_READ_PERMISSION)


def test_the_committed_inventory_is_up_to_date() -> None:
    expected = render_markdown(route_inventory(create_app()))
    assert INVENTORY.read_text() == expected, (
        "run: cd backend && uv run python scripts/route_inventory.py "
        "../docs/security/route-inventory.md"
    )
