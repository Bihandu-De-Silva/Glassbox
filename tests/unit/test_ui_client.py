"""What the page may say about an application after each answer of the service."""

import json
from collections.abc import Callable

import httpx2
import pytest

from glassbox.ui import client
from glassbox.ui.client import NotSaved, Receipt, Refused, Unavailable, Unsure
from glassbox.ui.state import new_attempt
from glassbox.ui.text import LANGUAGES

RECEIPT = {"reference": "GBX-7K2M-9QPD", "access_code": "A" * 32, "status": "approved"}
CREDENTIALS = {"reference": "GBX-7K2M-9QPD", "access_code": "A" * 32}


def http(answer: Callable[[httpx2.Request], httpx2.Response]) -> httpx2.Client:
    return httpx2.Client(base_url="http://service", transport=httpx2.MockTransport(answer))


def failing(error: type[httpx2.TransportError]) -> httpx2.Client:
    def answer(_: httpx2.Request) -> httpx2.Response:
        raise error("planned")

    return http(answer)


def problem(status: int, code: str) -> httpx2.Client:
    return http(lambda _: httpx2.Response(status, json={"code": code, "errors": []}))


@pytest.mark.parametrize("error", [httpx2.ConnectError, httpx2.ConnectTimeout])
def test_an_application_that_never_left_is_not_saved(error: type[httpx2.TransportError]) -> None:
    assert client.submit(failing(error), {}, "key") == NotSaved()


@pytest.mark.parametrize(
    "error", [httpx2.ReadTimeout, httpx2.ReadError, httpx2.RemoteProtocolError, httpx2.WriteError]
)
def test_a_lost_answer_is_never_called_not_saved(error: type[httpx2.TransportError]) -> None:
    assert client.submit(failing(error), {}, "key") == Unsure()


def test_a_service_without_its_database_saved_nothing() -> None:
    assert client.submit(problem(503, "database_unavailable"), {}, "key") == NotSaved()


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(500, json={"code": "internal_error", "errors": []}),
        httpx2.Response(502, text="<html>Bad gateway</html>"),
        httpx2.Response(503, text="Service unavailable"),
        httpx2.Response(201, text="cut off"),
    ],
)
def test_an_unclear_answer_leaves_it_open(answer: httpx2.Response) -> None:
    assert client.submit(http(lambda _: answer), {}, "key") == Unsure()


def test_an_attempt_keeps_its_key_until_the_answer_is_clear() -> None:
    first = new_attempt({"income": 1.0})

    lost = first.after(Unsure())
    assert lost is not None
    assert (lost.key, lost.application, lost.sending) == (first.key, first.application, False)

    # The service is down now, but the first request may have been stored.
    assert lost.after(NotSaved()) == lost
    assert lost.after(Receipt.model_validate(RECEIPT)) is None


def test_an_attempt_ends_when_the_service_was_never_reached() -> None:
    assert new_attempt({}).after(NotSaved()) is None
    assert new_attempt({}).after(Refused({"income": "missing"})) is None


@pytest.mark.parametrize(
    "service",
    [
        failing(httpx2.ConnectError),
        failing(httpx2.ReadTimeout),
        problem(503, "database_unavailable"),
        problem(500, "internal_error"),
        http(lambda _: httpx2.Response(200, text="cut off")),
    ],
)
def test_a_status_that_cannot_be_read_is_unavailable(service: httpx2.Client) -> None:
    assert client.fetch_decision(service, CREDENTIALS, LANGUAGES) == Unavailable()


def test_the_status_is_unavailable_when_it_fails_after_the_sign_in() -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            return httpx2.Response(200, json={"token": "t", "expires_in": 900})
        return httpx2.Response(503, json={"code": "database_unavailable", "errors": []})

    assert client.fetch_decision(http(answer), CREDENTIALS, LANGUAGES) == Unavailable()


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(503, json={"code": "database_unavailable", "errors": []}),
        httpx2.Response(409, json={"code": "decision_not_final", "errors": []}),
        httpx2.Response(200, text="cut off"),
    ],
)
def test_an_outcome_is_shown_without_reasons_that_cannot_be_read(answer: httpx2.Response) -> None:
    decision_id = "3f2b0c1e-0000-4000-8000-000000000000"
    view = {"reference": "GBX-7K2M-9QPD", "status": "not_approved", "decision_id": decision_id}

    def service(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            return httpx2.Response(200, json={"token": "t", "expires_in": 900})
        return answer if "explanation" in request.url.path else httpx2.Response(200, json=view)

    found = client.fetch_decision(http(service), CREDENTIALS, LANGUAGES)

    assert found == client.DecisionView("GBX-7K2M-9QPD", "not_approved")


def test_secrets_stay_out_of_logs() -> None:
    assert RECEIPT["access_code"] not in repr(Receipt.model_validate_json(json.dumps(RECEIPT)))
