"""Every route, called by the wrong person, refuses (Phase 10 permission review).

Built from the route inventory, so a new route is covered without anyone adding it here:

* without a sign-in, every non-public route answers 401;
* a signed-in person who belongs to no organization and has no platform role gets 404 from
  every organization route (even for an organization that exists) and 403 from every
  platform route.
"""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.inventory import RouteAccess, route_inventory
from app.modules.identity.models import OrganizationRole
from tests.support import Factory

pytestmark = pytest.mark.integration

PARAM = re.compile(r"\{(\w+)\}")


def _url(row: RouteAccess, organization_id: uuid.UUID) -> str:
    def fill(match: re.Match[str]) -> str:
        return str(organization_id) if match.group(1) == "organization_id" else str(uuid.uuid4())

    return PARAM.sub(fill, row.path)


def _call(client: TestClient, row: RouteAccess, url: str, headers: dict[str, str]) -> int:
    body: dict[str, object] | None = {} if row.method in {"POST", "PUT", "PATCH"} else None
    return client.request(row.method, url, headers=headers, json=body).status_code


def test_no_route_answers_without_a_sign_in(
    app: FastAPI, client: TestClient, factory: Factory
) -> None:
    organization = factory.organization()
    rows = [row for row in route_inventory(app) if row.access != "public"]
    assert len(rows) > 100  # the inventory really found the API
    wrong = [
        (row.method, row.path, status)
        for row in rows
        if (status := _call(client, row, _url(row, organization.id), {})) != 401
    ]
    assert wrong == []


def test_a_stranger_reaches_no_organization_and_no_platform_route(
    app: FastAPI, client: TestClient, factory: Factory
) -> None:
    organization = factory.organization()
    factory.member(organization, OrganizationRole.ADMIN)  # the organization is in use
    stranger = factory.login(factory.user())
    wrong = []
    for row in route_inventory(app):
        if row.access.startswith("org:"):
            expected = 404
        elif row.access.startswith("platform:"):
            expected = 403
        else:
            continue
        status = _call(client, row, _url(row, organization.id), stranger)
        if status != expected:
            wrong.append((row.method, row.path, status))
    assert wrong == []
