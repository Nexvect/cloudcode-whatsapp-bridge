"""The Graph client against recorded-shape responses (no network, no live Meta calls)."""

from __future__ import annotations

from typing import Any

import httpx2 as httpx
import pytest

from app.core.errors import TransientError
from app.infrastructure.meta import (
    MetaApiError,
    MetaAppCredentials,
    MetaErrorKind,
    MetaGraphClient,
    MetaNotConfiguredError,
    MetaOutcomeUnknownError,
    MetaTransientError,
)
from app.infrastructure.meta.errors import classify
from app.infrastructure.meta.fake import FakeMeta


def make_client(handler: Any, *, credentials: bool = True) -> MetaGraphClient:
    return MetaGraphClient(
        base_url="https://graph.test",
        api_version="v27.0",
        credentials=MetaAppCredentials(FakeMeta.APP_ID, FakeMeta.APP_SECRET)
        if credentials
        else None,
        transport=httpx.MockTransport(handler),
        retry_delay_seconds=0,
    )


@pytest.fixture
def fake() -> FakeMeta:
    return FakeMeta()


@pytest.fixture
def client(fake: FakeMeta) -> MetaGraphClient:
    return make_client(fake.handle)


def test_full_standard_flow_against_the_fake(client: MetaGraphClient, fake: FakeMeta) -> None:
    grant = client.exchange_code("fake-standard-abc")
    assert "fake-token" not in repr(grant)  # repr=False keeps the token out of logs

    info = client.debug_token(grant.access_token)
    waba = fake.waba_id(grant.access_token)
    assert info.is_valid
    assert info.target_ids("whatsapp_business_management") == [waba]

    account = client.get_messaging_account(grant.access_token, waba)
    assert account.owner_business_info is not None
    phones = client.list_phone_numbers(grant.access_token, waba)
    assert [p.is_registered for p in phones] == [False]

    client.register_phone_number(grant.access_token, phones[0].id, "123456")
    assert client.list_phone_numbers(grant.access_token, waba)[0].is_registered

    client.subscribe_app(grant.access_token, waba)
    assert client.subscribed_app_ids(grant.access_token, waba) == {fake.app_id}

    templates = list(client.list_templates(grant.access_token, waba))
    assert [t.name for t in templates] == ["order_update", "spring_sale", "new_arrivals"]


def test_token_goes_in_header_with_appsecret_proof_never_in_url() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "1", "name": "x"})

    make_client(handler).get_messaging_account("secret-token", "1")
    request = seen[0]
    assert "secret-token" not in str(request.url)
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert "appsecret_proof=" in str(request.url)
    assert request.url.path == "/v27.0/1"


def test_get_is_retried_on_5xx_then_succeeds() -> None:
    responses = iter([httpx.Response(503), httpx.Response(200, json={"id": "1"})])
    client = make_client(lambda _request: next(responses))
    assert client.get_messaging_account("t", "1").id == "1"


def test_post_is_not_retried_inline() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"error": {"code": 2, "message": "temporary"}})

    with pytest.raises(MetaTransientError):
        make_client(handler).subscribe_app("t", "1")
    assert calls == 1  # the Celery step retries later; a duplicate write here could be harmful


def test_network_errors_become_transient() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(MetaTransientError) as excinfo:
        make_client(handler).get_messaging_account("t", "1")
    assert excinfo.value.retryable


def test_revoked_token_is_an_auth_error(client: MetaGraphClient, fake: FakeMeta) -> None:
    token = client.exchange_code("fake-standard-x").access_token
    fake.revoked_tokens.add(token)
    with pytest.raises(MetaApiError) as excinfo:
        client.list_phone_numbers(token, fake.waba_id(token))
    error = excinfo.value
    assert error.error_kind is MetaErrorKind.AUTH
    assert "Reconnect" in error.message  # user-safe text, not Meta's raw message
    assert error.diagnostic["meta_code"] == 190
    assert error.diagnostic["fbtrace_id"] == "FakeTrace"


def test_bad_code_is_not_retried(client: MetaGraphClient) -> None:
    with pytest.raises(MetaApiError) as excinfo:
        client.exchange_code("fake-badcode-1")
    assert not isinstance(excinfo.value, MetaTransientError)


def test_pagination_never_follows_foreign_next_urls() -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if "after=" in str(request.url):
            return httpx.Response(200, json={"data": [{"id": "2", "name": "b", "language": "en"}]})
        return httpx.Response(
            200,
            json={
                "data": [{"id": "1", "name": "a", "language": "en"}],
                "paging": {"cursors": {"after": "c"}, "next": "https://evil.example/steal"},
            },
        )

    names = [t.name for t in make_client(handler).list_templates("t", "w")]
    assert names == ["a", "b"]
    assert set(hosts) == {"graph.test"}


def test_missing_app_credentials_is_a_clear_error() -> None:
    with pytest.raises(MetaNotConfiguredError):
        make_client(lambda _r: httpx.Response(200), credentials=False).exchange_code("c")


@pytest.mark.parametrize(
    ("status", "code", "kind"),
    [
        (400, 190, MetaErrorKind.AUTH),
        (403, 200, MetaErrorKind.PERMISSION),
        (400, 80007, MetaErrorKind.RATE_LIMITED),
        (429, None, MetaErrorKind.RATE_LIMITED),
        (502, None, MetaErrorKind.TRANSIENT),
        (400, 100, MetaErrorKind.INVALID),
        (400, 999999, MetaErrorKind.UNKNOWN),
    ],
)
def test_error_classification(status: int, code: int | None, kind: MetaErrorKind) -> None:
    assert classify(status, code) is kind


# --- the double-send guard (spec 10.6) -----------------------------------------------------------


def test_outcome_unknown_is_never_a_retryable_error() -> None:
    # Celery's AppTask retries every TransientError. A lost answer to a send must not be one,
    # or a worker would send the same message again.
    assert not issubclass(MetaOutcomeUnknownError, TransientError)
    assert not issubclass(MetaOutcomeUnknownError, MetaTransientError)
    assert MetaOutcomeUnknownError(MetaErrorKind.UNKNOWN).retryable is False


def test_read_timeout_on_send_is_outcome_unknown_and_sent_once() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("no answer", request=request)

    with pytest.raises(MetaOutcomeUnknownError):
        make_client(handler).send_message("t", "1", {"to": "923001234567", "type": "text"})
    assert calls == 1


def test_connection_refused_on_send_is_transient() -> None:
    # The request never left, so trying again cannot cause a duplicate.
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(MetaTransientError):
        make_client(handler).send_message("t", "1", {"to": "923001234567", "type": "text"})


def test_read_timeout_on_a_read_stays_transient() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(MetaTransientError):
        make_client(handler).get_messaging_account("t", "1")
