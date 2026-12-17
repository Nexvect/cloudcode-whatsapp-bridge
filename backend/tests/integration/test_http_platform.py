"""Health checks, middleware and the error format, through the real HTTP stack."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api import health

pytestmark = pytest.mark.integration


class TestHealth:
    def test_live(self, client: TestClient) -> None:
        response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_ready_when_dependencies_are_up(self, client: TestClient) -> None:
        response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}

    def test_not_ready_when_redis_is_down(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class BrokenRedis:
            def ping(self) -> None:
                raise ConnectionError("redis://user:secret@host is unreachable")

        monkeypatch.setattr(health, "get_redis", BrokenRedis)
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["checks"] == {"database": "ok", "redis": "error"}
        assert "secret" not in response.text  # failure details never reach the client


class TestRequestId:
    def test_generated_when_missing(self, client: TestClient) -> None:
        assert client.get("/health/live").headers["X-Request-ID"].startswith("req_")

    def test_valid_inbound_id_is_kept(self, client: TestClient) -> None:
        response = client.get("/health/live", headers={"X-Request-ID": "trace-1234567890"})
        assert response.headers["X-Request-ID"] == "trace-1234567890"

    def test_unsafe_inbound_id_is_replaced(self, client: TestClient) -> None:
        response = client.get("/health/live", headers={"X-Request-ID": "<script>x</script>"})
        assert response.headers["X-Request-ID"].startswith("req_")


def test_security_headers_are_set(client: TestClient) -> None:
    headers = client.get("/health/live").headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert headers["Cache-Control"] == "no-store"


class TestErrorFormat:
    def test_unknown_route_uses_standard_error_shape(self, client: TestClient) -> None:
        response = client.get("/api/v1/does-not-exist")
        assert response.status_code == 404
        error = response.json()["error"]
        assert error["code"] == "NOT_FOUND"
        assert error["request_id"] == response.headers["X-Request-ID"]

    def test_unexpected_exception_returns_generic_500(self, client: TestClient) -> None:
        def explode() -> None:
            raise RuntimeError("database password is hunter2")

        client.app.add_api_route("/boom", explode)  # type: ignore[attr-defined]
        response = client.get("/boom")
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "INTERNAL_ERROR"
        assert "hunter2" not in response.text  # internals never leak to the client
