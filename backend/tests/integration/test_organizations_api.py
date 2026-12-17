"""The reference module end to end: HTTP → service → database → outbox."""

from __future__ import annotations

from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.infrastructure.outbox import OutboxEvent, OutboxStatus
from app.modules.identity.models import PlatformRole
from app.modules.organizations.models import Organization
from tests.support import Factory

pytestmark = pytest.mark.integration

URL = "/api/v1/organizations"
ALI = {"name": "Ali Shoes", "slug": "ali-shoes", "timezone": "Asia/Karachi"}


@pytest.fixture
def client(client: TestClient, factory: Factory) -> TestClient:
    """In this module the default client is signed in as a platform super admin."""
    admin = factory.user(platform_role=PlatformRole.SUPER_ADMIN)
    client.headers.update(factory.login(admin))
    return client


def count(session: Session, model: type[object]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


class TestCreate:
    def test_creates_organization_and_outbox_event_together(
        self, client: TestClient, db_session: Session
    ) -> None:
        response = client.post(URL, json=ALI)

        assert response.status_code == 201
        body = response.json()
        assert body["slug"] == "ali-shoes"
        assert body["status"] == "active"
        assert UUID(body["id"]).version == 7

        event = db_session.scalars(select(OutboxEvent)).one()
        assert event.event_type == "organization.created"
        assert event.aggregate_id == UUID(body["id"])
        assert event.status is OutboxStatus.PENDING
        assert event.request_id == response.headers["X-Request-ID"]  # traceable to the request

    def test_duplicate_slug_is_a_conflict(self, client: TestClient, db_session: Session) -> None:
        assert client.post(URL, json=ALI).status_code == 201
        response = client.post(URL, json={**ALI, "name": "Other"})

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "ORGANIZATION_SLUG_TAKEN"
        assert count(db_session, Organization) == 1
        assert count(db_session, OutboxEvent) == 1  # the failed request wrote no event

    def test_validation_errors_do_not_echo_input(self, client: TestClient) -> None:
        response = client.post(URL, json={"name": "x", "slug": "BAD SLUG secret-ish"})

        assert response.status_code == 422
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert error["details"]["errors"][0]["loc"] == ["body", "slug"]
        assert "secret-ish" not in response.text


class TestIdempotency:
    def test_retry_with_same_key_returns_original_result(
        self, client: TestClient, db_session: Session
    ) -> None:
        headers = {"Idempotency-Key": "create-ali-0001"}
        first = client.post(URL, json=ALI, headers=headers)
        second = client.post(URL, json=ALI, headers=headers)

        assert first.status_code == second.status_code == 201
        assert first.json() == second.json()
        assert second.headers["Idempotent-Replayed"] == "true"
        assert count(db_session, Organization) == 1
        assert count(db_session, OutboxEvent) == 1

    def test_same_key_with_different_body_is_rejected(self, client: TestClient) -> None:
        headers = {"Idempotency-Key": "create-ali-0002"}
        assert client.post(URL, json=ALI, headers=headers).status_code == 201
        response = client.post(URL, json={**ALI, "slug": "other-shop"}, headers=headers)

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    def test_malformed_key_is_rejected(self, client: TestClient) -> None:
        response = client.post(URL, json=ALI, headers={"Idempotency-Key": "bad key!"})
        assert response.status_code == 422


class TestRead:
    def test_get_by_id(self, client: TestClient) -> None:
        created = client.post(URL, json=ALI).json()
        response = client.get(f"{URL}/{created['id']}")
        assert response.status_code == 200
        assert response.json() == created

    def test_missing_organization(self, client: TestClient) -> None:
        response = client.get(f"{URL}/00000000-0000-7000-8000-000000000000")
        assert response.status_code == 404
        # Generic code on purpose: "does not exist" and "not yours" must look identical.
        assert response.json()["error"]["code"] == "NOT_FOUND"

    def test_cursor_pagination_walks_all_pages(self, client: TestClient) -> None:
        for number in range(5):
            client.post(URL, json={"name": f"Shop {number}", "slug": f"shop-{number}"})

        seen: list[str] = []
        cursor: str | None = None
        while True:
            params: dict[str, str | int] = {"limit": 2, **({"after": cursor} if cursor else {})}
            page = client.get(URL, params=params).json()
            seen += [item["slug"] for item in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break

        assert seen == [f"shop-{number}" for number in range(5)]


class TestAccessControl:
    def test_requests_are_rejected_without_authentication(self, app: FastAPI) -> None:
        with TestClient(app, base_url="https://testserver") as anonymous:
            response = anonymous.post(URL, json=ALI)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    def test_platform_support_can_list_but_not_create(self, app: FastAPI, factory: Factory) -> None:
        support = factory.user(platform_role=PlatformRole.ADMIN_SUPPORT)
        headers = factory.login(support)
        with TestClient(app, base_url="https://testserver") as other:
            assert other.get(URL, headers=headers).status_code == 200
            response = other.post(URL, json=ALI, headers=headers)
        assert response.status_code == 403

    def test_client_admin_cannot_create_organizations(self, app: FastAPI, factory: Factory) -> None:
        _, headers = factory.org_with_admin()
        with TestClient(app, base_url="https://testserver") as other:
            response = other.post(URL, json=ALI, headers=headers)
        assert response.status_code == 403
