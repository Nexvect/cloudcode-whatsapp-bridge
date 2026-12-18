"""Operator commands: the local-only guard and the load report's arithmetic."""

from __future__ import annotations

import json

import pytest

from app.cli import _inbound_body, _require_local_url, percentile


@pytest.mark.parametrize(
    "url",
    ["http://localhost:8000", "http://127.0.0.1:8000/", "http://[::1]:8000", "http://api:8000"],
)
def test_local_addresses_are_allowed(url: str) -> None:
    assert not _require_local_url(url).endswith("/")


@pytest.mark.parametrize(
    "url",
    [
        "https://graph.facebook.com",
        "https://app.example.com",
        "http://10.0.0.5:8000",
        "http://localhost.example.com",
        "not a url",
    ],
)
def test_other_addresses_are_refused(url: str) -> None:
    with pytest.raises(SystemExit):
        _require_local_url(url)


def test_percentile_uses_nearest_rank() -> None:
    samples = [float(n) for n in range(1, 101)]
    assert percentile(samples, 0.5) == 50.0
    assert percentile(samples, 0.95) == 95.0
    assert percentile(samples, 0.99) == 99.0
    assert percentile([3.0], 0.99) == 3.0
    assert percentile([], 0.5) == 0.0


def test_inbound_body_is_a_meta_text_message() -> None:
    body = json.loads(
        _inbound_body(waba_id="2", phone_number_id="3", sender="923001", name="A", text="Hi")
    )
    value = body["entry"][0]["changes"][0]["value"]
    assert value["metadata"]["phone_number_id"] == "3"
    assert value["messages"][0]["text"]["body"] == "Hi"
    assert value["messages"][0]["id"].startswith("wamid.SIM")
