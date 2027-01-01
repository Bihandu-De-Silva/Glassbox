"""Sign-in, the status of one application, and that nobody else can open it."""

import hashlib
import hmac
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jwt
import pytest
from api_helpers import AUDIT_KEY, CONFIGS, HIGH_RISK, LOW_RISK, assert_problem, submit
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import Engine, text

from glassbox.api import access, create_app
from glassbox.api.tokens import LIFETIME, create_token
from glassbox.domain import CaseState

UNKNOWN = "GBX-ZZZZ-ZZZZ"
TOKEN_KEY = hmac.digest(AUDIT_KEY.encode(), b"token-signing-key", "sha256")


def sign_in(client: TestClient, reference: str, code: str) -> Response:
    body = {"reference": reference, "access_code": code}
    return client.post("/v1/auth/applicant", json=body)


def show(client: TestClient, reference: str, token: str) -> Response:
    headers = {"Authorization": f"Bearer {token}"}
    return client.get(f"/v1/applications/{reference}", headers=headers)


def apply_and_sign_in(client: TestClient, body: dict[str, Any]) -> tuple[str, str]:
    submission = submit(client, body).json()
    answer = sign_in(client, submission["reference"], submission["access_code"])
    return submission["reference"], answer.json()["token"]


# Sign-in


@pytest.mark.usefixtures("engine")
def test_reference_and_code_are_exchanged_for_a_token(client: TestClient) -> None:
    submission = submit(client, LOW_RISK).json()

    response = sign_in(client, submission["reference"], submission["access_code"])

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    answer = response.json()
    assert answer.keys() == {"token", "expires_in"}
    claims = jwt.decode(answer["token"], TOKEN_KEY, algorithms=["HS256"])
    assert (claims["sub"], claims["role"]) == (submission["reference"], "applicant")
    assert claims["exp"] - claims["iat"] == answer["expires_in"] == LIFETIME.total_seconds()


@pytest.mark.usefixtures("engine")
def test_wrong_reference_and_wrong_code_get_the_same_answer(client: TestClient) -> None:
    first, second = (submit(client, LOW_RISK).json() for _ in range(2))

    answers = [
        sign_in(client, UNKNOWN, first["access_code"]),
        sign_in(client, UNKNOWN, ""),
        sign_in(client, first["reference"], "A" * 32),
        sign_in(client, first["reference"], ""),
        sign_in(client, first["reference"], second["access_code"]),
    ]

    for answer in answers:
        assert_problem(answer, 401, "sign_in_failed")
        assert answer.headers["www-authenticate"] == "Bearer"
    assert len({answer.text for answer in answers}) == 1


@pytest.mark.usefixtures("engine")
def test_unknown_reference_costs_as_much_time_as_a_wrong_code(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    compared: list[str] = []

    class Recorder:
        def verify(self, stored: str, code: str) -> bool:
            compared.append(stored)
            return hasher.verify(stored, code)

    hasher = access._HASHER
    reference = submit(client, LOW_RISK).json()["reference"]
    monkeypatch.setattr(access, "_HASHER", Recorder())
    sign_in(client, reference, "wrong")
    sign_in(client, UNKNOWN, "wrong")

    # The settings of Argon2id decide how long a comparison takes. They come before the salt.
    known, unknown = (stored.split("$")[:4] for stored in compared)
    assert known == unknown


@pytest.mark.usefixtures("engine")
@pytest.mark.parametrize(
    "content",
    [
        "{}",
        '{"reference": "GBX-ZZZZ-ZZZZ"}',
        '{"reference": 1, "access_code": "secret-4711"}',
        '{"reference": "GBX-ZZZZ-ZZZZ", "access_code": "secret-4711", "role": "officer"}',
        '{"reference": "GBX-ZZZZ-ZZZZ", "access_code": "secret-4711 \\ud800"}',
        '{"reference": "\\ud800", "access_code": "secret-4711"}',
        json.dumps({"reference": UNKNOWN, "access_code": "secret-4711" * 10}),
    ],
)
def test_malformed_sign_in_is_refused_without_repeating_it(
    client: TestClient, content: str
) -> None:
    headers = {"Content-Type": "application/json"}
    response = client.post("/v1/auth/applicant", content=content, headers=headers)

    assert assert_problem(response, 422, "invalid_request")["errors"]
    assert "4711" not in response.text


def test_no_sign_in_after_the_application_was_erased(client: TestClient, engine: Engine) -> None:
    submission = submit(client, LOW_RISK).json()
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM applications"))

    response = sign_in(client, submission["reference"], submission["access_code"])

    assert_problem(response, 401, "sign_in_failed")


@pytest.mark.usefixtures("engine")
def test_logs_hold_neither_code_nor_token(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    submission = submit(client, LOW_RISK).json()
    token = sign_in(client, submission["reference"], submission["access_code"]).json()["token"]
    show(client, submission["reference"], token)
    show(client, submission["reference"], token + "x")

    assert submission["access_code"] not in caplog.text
    assert token not in caplog.text


# Status


@pytest.mark.usefixtures("engine")
@pytest.mark.parametrize(
    ("body", "status"),
    [(LOW_RISK, "approved"), (HIGH_RISK, "in_review")],
    ids=["approved", "decline proposed"],
)
def test_status_after_submission(client: TestClient, body: dict[str, Any], status: str) -> None:
    reference, token = apply_and_sign_in(client, body)

    response = show(client, reference, token)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    answer = response.json()
    assert answer.keys() == {"reference", "status", "decision_id", "contest"}
    assert (answer["reference"], answer["status"]) == (reference, status)


STATUS = {
    CaseState.SCORED: "in_review",
    CaseState.IN_REVIEW: "in_review",
    CaseState.FINAL_APPROVED: "approved",
    CaseState.FINAL_DECLINED: "not_approved",
    CaseState.CONTESTED: "in_review",
    CaseState.FINAL_UPHELD: "not_approved",
}


def test_every_state_has_a_public_status(client: TestClient, engine: Engine) -> None:
    reference, token = apply_and_sign_in(client, HIGH_RISK)

    shown = {}
    with engine.begin() as connection:  # So that this test can jump to every state
        for rule in ("state_steps", "contest_recorded", "contest_decided"):
            connection.execute(text(f"DROP TRIGGER decisions_{rule}"))
    for state in CaseState:
        with engine.begin() as connection:
            change = "UPDATE decisions SET state = :state, reviewer_id = 'officer'"
            connection.execute(text(change), {"state": state})
        shown[state] = show(client, reference, token).json()["status"]

    assert shown == STATUS


# Ownership


def endpoints_with_a_reference() -> list[tuple[str, str]]:
    paths = create_app(CONFIGS).openapi()["paths"]
    return [
        (method.upper(), path)
        for path, operations in paths.items()
        for method in operations
        if "{reference}" in path
    ]


def test_there_are_endpoints_to_check() -> None:
    assert ("GET", "/v1/applications/{reference}") in endpoints_with_a_reference()


@pytest.mark.usefixtures("engine")
@pytest.mark.parametrize(("method", "path"), endpoints_with_a_reference())
def test_token_opens_only_its_own_application(client: TestClient, method: str, path: str) -> None:
    own, token = apply_and_sign_in(client, LOW_RISK)
    other, _ = apply_and_sign_in(client, HIGH_RISK)

    def call(reference: str, headers: dict[str, str]) -> Response:
        return client.request(method, path.format(reference=reference), headers=headers)

    signed_in = {"Authorization": f"Bearer {token}"}
    assert call(own, signed_in).status_code != 404
    existing, unknown = call(other, signed_in), call(UNKNOWN, signed_in)
    assert_problem(existing, 404, "application_not_found")
    assert existing.text == unknown.text
    assert existing.headers == unknown.headers
    for reference in (own, UNKNOWN):
        assert_problem(call(reference, {}), 401, "not_signed_in")


@pytest.mark.usefixtures("engine")
def test_token_for_a_decision_that_does_not_exist(client: TestClient) -> None:
    token = create_token(SecretStr(AUDIT_KEY), UNKNOWN, datetime.now(UTC))

    assert_problem(show(client, UNKNOWN, token), 404, "application_not_found")


# Tokens that must not work


def forge(
    changes: dict[str, Any] | None = None,
    *,
    without: str = "",
    key: bytes | str = TOKEN_KEY,
    algorithm: str = "HS256",
) -> Callable[[str], str]:
    """Make a token that is right apart from the given difference."""

    def make(reference: str) -> str:
        now = datetime.now(UTC)
        claims = {
            "sub": reference,
            "role": "applicant",
            "ver": 1,
            "iat": now,
            "exp": now + LIFETIME,
        }
        claims |= changes or {}
        claims.pop(without, None)
        return jwt.encode(claims, key, algorithm=algorithm)

    return make


def altered(reference: str) -> str:
    """Put another application into a token with a valid signature."""
    header, _, signature = forge()(UNKNOWN).split(".")
    _, claims, _ = forge()(reference).split(".")
    return f"{header}.{claims}.{signature}"


def expired(reference: str) -> str:
    issued = datetime.now(UTC) - LIFETIME - timedelta(seconds=1)
    return create_token(SecretStr(AUDIT_KEY), reference, issued)


@pytest.mark.usefixtures("engine")
def test_forged_token_would_work_without_its_difference(client: TestClient) -> None:
    reference = submit(client, LOW_RISK).json()["reference"]

    assert show(client, reference, forge()(reference)).status_code == 200


@pytest.mark.filterwarnings("ignore::jwt.InsecureKeyLengthWarning")  # From HS384
@pytest.mark.usefixtures("engine")
@pytest.mark.parametrize(
    "make",
    [
        pytest.param(expired, id="expired"),
        pytest.param(altered, id="altered"),
        pytest.param(forge(algorithm="none", key=""), id="unsigned"),
        pytest.param(lambda reference: forge()(reference).rpartition(".")[0] + ".", id="cut off"),
        pytest.param(forge(key=hashlib.sha256(b"guess").digest()), id="another key"),
        pytest.param(forge(key=AUDIT_KEY.encode()), id="the audit key itself"),
        pytest.param(forge(algorithm="HS384"), id="another algorithm"),
        pytest.param(forge({"role": "officer"}), id="another role"),
        *(pytest.param(forge(without=name), id=f"no {name}") for name in ("sub", "role", "exp")),
        pytest.param(lambda _: "", id="empty"),
        pytest.param(lambda _: "a.b.c", id="nonsense"),
    ],
)
def test_token_is_refused(client: TestClient, make: Callable[[str], str]) -> None:
    reference = submit(client, LOW_RISK).json()["reference"]

    response = show(client, reference, make(reference))

    assert_problem(response, 401, "not_signed_in")
    assert response.headers["www-authenticate"] == "Bearer"


# Health


def test_service_without_a_database_is_alive_but_not_ready(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "alive"}
    assert_problem(client.get("/readyz"), 503, "database_unavailable")


def test_service_with_a_database_is_ready(client: TestClient, engine: Engine) -> None:
    submit(client, LOW_RISK)

    assert client.get("/readyz").json() == {"status": "ready"}

    with engine.begin() as connection:  # As if the newest migration had not run
        connection.execute(text("DROP INDEX IF EXISTS uq_applications_idempotency_key_hash"))
        connection.execute(
            text("ALTER TABLE applications RENAME COLUMN idempotency_key_hash TO before")
        )
    assert_problem(client.get("/readyz"), 503, "database_unavailable")


def test_unreadable_database_is_not_ready(client: TestClient, database: Path) -> None:
    database.write_bytes(b"this is not a database " * 100)

    assert client.get("/healthz").status_code == 200
    assert_problem(client.get("/readyz"), 503, "database_unavailable")


# The contract


def test_contract_describes_errors_as_they_are_sent() -> None:
    schema = create_app(CONFIGS).openapi()

    assert "HTTPValidationError" not in json.dumps(schema)
    view = schema["components"]["schemas"]["ApplicationView"]
    assert view["properties"].keys() == {"reference", "status", "decision_id", "contest"}
    assert schema["components"]["schemas"]["PublicStatus"]["enum"] == [
        "approved",
        "in_review",
        "not_approved",
    ]
