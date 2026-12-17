"""Unit tests for infrastructure helpers, schemas and worker wiring (no database)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.infrastructure.idempotency import fingerprint
from app.infrastructure.outbox import EventEnvelope
from app.infrastructure.outbox.relay import MAX_BACKOFF_SECONDS, retry_delay
from app.modules.organizations import OrganizationCreate
from app.workers import maintenance
from app.workers.celery_app import celery_app
from app.workers.event_routes import EVENT_ROUTES


class TestIdempotencyFingerprint:
    def test_key_order_does_not_matter(self) -> None:
        assert fingerprint({"a": 1, "b": 2}) == fingerprint({"b": 2, "a": 1})

    def test_different_payloads_differ(self) -> None:
        assert fingerprint({"a": 1}) != fingerprint({"a": 2})


class TestOutboxBackoff:
    def test_grows_exponentially(self) -> None:
        assert [retry_delay(n).total_seconds() for n in (1, 2, 3)] == [2, 4, 8]

    def test_is_capped(self) -> None:
        assert retry_delay(30) == timedelta(seconds=MAX_BACKOFF_SECONDS)


def test_event_envelope_survives_a_json_round_trip() -> None:
    envelope = EventEnvelope(
        event_id=UUID(int=1),
        event_type="organization.created",
        aggregate_type="organization",
        aggregate_id=UUID(int=2),
        organization_id=None,
        request_id="req_123456789",
        occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
        payload={"slug": "ali-shoes"},
    )
    assert EventEnvelope.from_message(envelope.to_message()) == envelope


class TestOrganizationCreateSchema:
    def test_slug_is_normalised(self) -> None:
        data = OrganizationCreate(name="  Ali Shoes ", slug=" Ali-Shoes ")
        assert (data.name, data.slug, data.timezone) == ("Ali Shoes", "ali-shoes", "UTC")

    @pytest.mark.parametrize("slug", ["ab", "ali shoes", "-ali", "ali--shoes", "ali_shoes"])
    def test_invalid_slugs_are_rejected(self, slug: str) -> None:
        with pytest.raises(ValidationError):
            OrganizationCreate(name="Ali", slug=slug)

    def test_unknown_timezone_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Unknown time zone"):
            OrganizationCreate(name="Ali", slug="ali-shoes", timezone="Mars/Olympus")

    def test_unknown_fields_are_rejected(self) -> None:
        # Mass-assignment protection: clients cannot set fields we did not declare.
        with pytest.raises(ValidationError):
            OrganizationCreate.model_validate({"name": "Ali", "slug": "ali-shoes", "status": "x"})


class TestWorkerWiring:
    def test_every_routed_task_is_registered(self) -> None:
        celery_app.loader.import_default_modules()
        for routes in EVENT_ROUTES.values():
            for route in routes:
                assert route.task_name in celery_app.tasks

    def test_celery_accepts_json_only(self) -> None:
        assert celery_app.conf.accept_content == ["json"]
        assert celery_app.conf.task_acks_late is True

    def test_publisher_sends_one_task_per_subscriber(self, monkeypatch: pytest.MonkeyPatch) -> None:
        sent: list[dict[str, Any]] = []
        monkeypatch.setattr(
            celery_app, "send_task", lambda name, **kwargs: sent.append({"name": name, **kwargs})
        )
        envelope = EventEnvelope(
            event_id=UUID(int=1),
            event_type="organization.created",
            aggregate_type="organization",
            aggregate_id=UUID(int=2),
            organization_id=UUID(int=2),
            request_id=None,
            occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
            payload={},
        )
        maintenance.CeleryEventPublisher().publish(envelope)
        assert [call["name"] for call in sent] == ["organizations.handle_organization_created"]
        assert sent[0]["kwargs"] == {"envelope": envelope.to_message()}
        assert sent[0]["queue"] == "default"
