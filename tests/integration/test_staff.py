"""Staff accounts, sign-in, and who may call which endpoint."""

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any
from uuid import uuid4

import jwt
import pytest
from api_helpers import AUDIT_KEY, CONFIGS, LOW_RISK, assert_problem, bearer, staff_token, submit
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from glassbox.api import create_app
from glassbox.api.permissions import PERMISSIONS
from glassbox.api.staff import (
    DEMO_ACCOUNTS,
    DEMO_PASSWORD,
    StaffError,
    create_account,
    create_demo_accounts,
    disable_account,
    reset_password,
)
from glassbox.api.tokens import STAFF_LIFETIME, create_token, signing_key
from glassbox.audit import verify
from glassbox.cli import app as command
from glassbox.config import Environment
from glassbox.domain import Role
from glassbox.store import SqlAuditLog, get_staff_account

KEY = SecretStr(AUDIT_KEY)
PASSWORD = "a long enough password"  # noqa: S105

# Written by hand from the specification, and not read from the code
ANYBODY, APPLICANT = "anybody", "applicant"
OFFICER, AUDITOR, ADMIN = "officer", "auditor", "admin"
EXPECTED = {
    "GET /healthz": {ANYBODY},
    "GET /readyz": {ANYBODY},
    "GET /v1/sample-accounts": {ANYBODY},
    "POST /v1/applications": {ANYBODY},
    "POST /v1/auth/applicant": {ANYBODY},
    "POST /v1/auth/staff": {ANYBODY},
    "GET /v1/applications/{reference}": {APPLICANT},
    "GET /v1/decisions/{decision_id}/explanation": {APPLICANT, OFFICER, AUDITOR},
    "POST /v1/decisions/{decision_id}/contest": {APPLICANT},
    "GET /v1/reviews": {OFFICER},
    "GET /v1/reviews/{decision_id}": {OFFICER},
    "POST /v1/reviews/{decision_id}/preliminary": {OFFICER},
    "POST /v1/reviews/{decision_id}/decision": {OFFICER},
    "GET /v1/audit/decisions": {AUDITOR},
    "GET /v1/audit/decisions/{decision_id}": {AUDITOR},
    "POST /v1/audit/decisions/{decision_id}/replay": {AUDITOR},
    "GET /v1/audit/verify": {AUDITOR},
    "GET /v1/model": {AUDITOR},
    "GET /v1/operations/auto-approval": {OFFICER, AUDITOR, ADMIN},
    "GET /v1/oversight": {AUDITOR},
    "GET /v1/oversight/mine": {OFFICER},
    "GET /v1/users": {ADMIN},
    "POST /v1/users": {ADMIN},
    "POST /v1/users/{username}/disable": {ADMIN},
    "POST /v1/users/{username}/password": {ADMIN},
}


@pytest.fixture(autouse=True)
def _database_exists(engine: Engine) -> None:
    """Create the tables for every test here."""


def endpoints() -> list[str]:
    """List every endpoint, also one that the description of the API leaves out."""
    app = create_app(CONFIGS)
    routers = [app.router, *(getattr(route, "original_router", None) for route in app.routes)]
    routes = [route for router in routers if router for route in router.routes]
    return [
        f"{method} {route.path}"
        for route in routes
        if isinstance(route, APIRoute)
        for method in sorted(route.methods or ())
    ]


def sign_in(client: TestClient, username: str, password: str = PASSWORD) -> Any:
    credentials = {"username": username, "password": password}
    return client.post("/v1/auth/staff", json=credentials)


def account(engine: Engine, name: str = "jonas.weber", role: Role = Role.OFFICER) -> None:
    create_account(engine, KEY, name, role, PASSWORD, by="a test")


# The matrix of roles and endpoints


def test_every_endpoint_declares_who_may_call_it() -> None:
    assert sorted(endpoints()) == sorted(EXPECTED)
    assert {f"{method} {path}" for method, path in PERMISSIONS} == set(EXPECTED)


@pytest.mark.oversight
@pytest.mark.parametrize("endpoint", EXPECTED)
def test_each_role_can_call_what_it_may_and_nothing_else(
    client: TestClient, engine: Engine, endpoint: str
) -> None:
    method, path = endpoint.split()
    path = path.format(reference="GBX-0000-0000", decision_id=uuid4(), username="nobody")
    allowed = EXPECTED[endpoint]

    for role in Role:
        token = (
            create_token(KEY, "GBX-0000-0000", datetime.now(UTC))
            if role is Role.APPLICANT
            else staff_token(engine, role)
        )
        answer = client.request(method, path, headers=bearer(token))
        if ANYBODY in allowed or role.value in allowed:
            assert answer.status_code not in (401, 403), role
        else:
            assert_problem(answer, 403, "not_permitted")

    anonymous = client.request(method, path)
    if ANYBODY in allowed:
        assert anonymous.status_code not in (401, 403)
    else:
        assert_problem(anonymous, 401, "not_signed_in")


def test_an_endpoint_without_a_permission_is_refused_to_everybody(
    settings: None, engine: Engine
) -> None:
    app = create_app(CONFIGS)

    @app.get("/v1/forgotten")
    def forgotten() -> str:
        return "a secret"

    with TestClient(app) as client:
        for headers in ({}, bearer(staff_token(engine, Role.ADMIN))):
            assert_problem(client.get("/v1/forgotten", headers=headers), 403, "not_permitted")


# Tokens


def forged(changes: dict[str, Any], key: bytes | None = None, algorithm: str = "HS256") -> str:
    now = datetime.now(UTC)
    claims = {"sub": "test.auditor", "role": "auditor", "ver": 1, "iat": now}
    claims |= {"exp": now + STAFF_LIFETIME} | changes
    return jwt.encode(
        claims, "" if algorithm == "none" else key or signing_key(KEY), algorithm=algorithm
    )


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda: forged({"role": "admin"}), id="another role than the account has"),
        pytest.param(lambda: forged({"role": "admin"}, key=b"x" * 32), id="signed by others"),
        pytest.param(lambda: forged({}, algorithm="none"), id="unsigned"),
        pytest.param(lambda: forged({"exp": datetime.now(UTC) - timedelta(1)}), id="expired"),
        pytest.param(lambda: forged({"ver": 2}), id="another password"),
        pytest.param(lambda: forged({"sub": "test.nobody"}), id="no such account"),
        pytest.param(lambda: forged({"role": "root"}), id="an unknown role"),
    ],
)
def test_a_forged_staff_token_is_refused(
    client: TestClient, engine: Engine, make: Callable[[], str]
) -> None:
    good = staff_token(engine, Role.AUDITOR)
    path = f"/v1/decisions/{uuid4()}/explanation"
    assert client.get(path, headers=bearer(forged({}))).status_code == 404
    assert client.get(path, headers=bearer(good)).status_code == 404

    assert_problem(client.get(path, headers=bearer(make())), 401, "not_signed_in")


# Signing in


def test_a_password_is_exchanged_for_a_token_of_30_minutes(
    client: TestClient, engine: Engine
) -> None:
    account(engine)

    answer = sign_in(client, "jonas.weber")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    body = answer.json()
    assert (body["username"], body["role"], body["expires_in"]) == ("jonas.weber", "officer", 1800)
    claims = jwt.decode(body["token"], signing_key(KEY), algorithms=["HS256"])
    assert claims["exp"] - claims["iat"] == 1800
    path = f"/v1/decisions/{uuid4()}/explanation"
    assert client.get(path, headers=bearer(body["token"])).status_code == 404  # Signed in


def test_unknown_name_wrong_password_and_disabled_account_look_the_same(
    client: TestClient, engine: Engine
) -> None:
    account(engine)
    account(engine, "locked")
    disable_account(engine, KEY, "locked", by="a test")

    answers = [
        sign_in(client, "nobody"),
        sign_in(client, "jonas.weber", "not this password"),
        sign_in(client, "locked"),
    ]

    assert_problem(answers[0], 401, "sign_in_failed")
    assert len({answer.text for answer in answers}) == 1


def test_an_unknown_name_takes_as_long_as_a_wrong_password(
    client: TestClient, engine: Engine
) -> None:
    account(engine)

    def duration(name: str) -> float:
        started = time.perf_counter()
        assert sign_in(client, name, "not this password").status_code == 401
        return time.perf_counter() - started

    duration("nobody")  # The first request also opens connections.
    times = [(duration("nobody"), duration("jonas.weber")) for _ in range(9)]

    unknown, wrong = (median(column) for column in zip(*times, strict=True))
    assert 0.5 < unknown / wrong < 2


@pytest.mark.parametrize("change", ["disable", "reset"])
def test_a_change_ends_every_sign_in_at_once(
    client: TestClient, engine: Engine, change: str
) -> None:
    account(engine)
    token = sign_in(client, "jonas.weber").json()["token"]
    path = f"/v1/decisions/{uuid4()}/explanation"
    assert client.get(path, headers=bearer(token)).status_code == 404

    if change == "disable":
        disable_account(engine, KEY, "jonas.weber", by="a test")
    else:
        reset_password(engine, KEY, "jonas.weber", "another long password", by="a test")

    assert_problem(client.get(path, headers=bearer(token)), 401, "not_signed_in")


# Managing accounts


def test_an_administrator_manages_accounts_and_the_log_says_who_did_it(
    client: TestClient, engine: Engine
) -> None:
    headers = bearer(staff_token(engine, Role.ADMIN))
    new = {"username": "mia.berg", "role": "auditor", "password": PASSWORD}

    created = client.post("/v1/users", json=new, headers=headers)
    again = client.post("/v1/users", json=new, headers=headers)

    assert created.status_code == 201
    assert created.json() == {"username": "mia.berg", "role": "auditor", "disabled": False}
    assert_problem(again, 409, "username_taken")
    assert client.post("/v1/users/mia.berg/disable", headers=headers).status_code == 204
    assert sign_in(client, "mia.berg").status_code == 401
    password = {"password": "another long password"}
    answer = client.post("/v1/users/mia.berg/password", json=password, headers=headers)
    assert answer.status_code == 204
    assert sign_in(client, "mia.berg", "another long password").status_code == 200
    listed = client.get("/v1/users", headers=headers)
    assert "mia.berg" in {one["username"] for one in listed.json()}
    assert "hash" not in listed.text
    for path, body in (("disable", None), ("password", password)):
        missing = client.post(f"/v1/users/nobody/{path}", json=body, headers=headers)
        assert_problem(missing, 404, "account_not_found")
    with Session(engine) as session:
        types = list(session.scalars(text("SELECT type FROM audit_events ORDER BY sequence")))
        assert verify(SqlAuditLog(session), KEY).broken is None
    assert types == ["staff_created", "staff_disabled", "staff_password_reset"]


@pytest.mark.parametrize(
    "change",
    [{"role": "applicant"}, {"role": "root"}, {"password": "too short"}, {"username": "Mia Berg"}],
)
def test_an_impossible_account_is_refused_without_repeating_it(
    client: TestClient, engine: Engine, change: dict[str, str]
) -> None:
    new = {"username": "mia.berg", "role": "auditor", "password": PASSWORD} | change

    answer = client.post("/v1/users", json=new, headers=bearer(staff_token(engine, Role.ADMIN)))

    assert_problem(answer, 422, "invalid_request")
    assert "too short" not in answer.text


def test_the_database_has_no_account_for_an_applicant(engine: Engine) -> None:
    with pytest.raises(IntegrityError, match="ck_users_staff"), engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users VALUES ('x', 'applicant', 'h', 0, 0, 1, '2027-01-01')")
        )


def test_passwords_are_stored_as_argon2id_hashes(engine: Engine) -> None:
    account(engine)

    with Session(engine) as session:
        stored = get_staff_account(session, "jonas.weber")
    assert stored
    assert stored.password_hash.startswith("$argon2id$")
    assert PASSWORD not in stored.password_hash
    assert stored.password_hash not in repr(stored)


# The command line


def run(*arguments: str, code: int = 0, typed: str = "") -> str:
    result = CliRunner().invoke(command, arguments, input=typed)
    assert result.exit_code == code, result.output
    return result.output


def test_the_commands_create_disable_and_reset(
    settings: None, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(CONFIGS.parent)
    output = run(
        "staff", "create", "jonas.weber", "--role", "officer", typed=f"{PASSWORD}\n{PASSWORD}\n"
    )
    assert "Created jonas.weber as officer." in output
    assert PASSWORD not in output
    assert sign_in(client, "jonas.weber").status_code == 200

    run("staff", "disable", "jonas.weber")
    assert sign_in(client, "jonas.weber").status_code == 401

    run("staff", "reset", "jonas.weber", "--password", "another long password")
    assert sign_in(client, "jonas.weber", "another long password").status_code == 200

    assert "no such account" in run("staff", "disable", "nobody", code=1)
    taken = run("staff", "create", "jonas.weber", "--role", "admin", "--password", PASSWORD, code=1)
    assert "this name is taken" in taken
    wrong = run("staff", "create", "x", "--role", "chief", "--password", "hunter2", code=1)
    assert "account: username" in wrong
    assert "hunter2" not in wrong


# Demo accounts


def test_demo_accounts_exist_in_the_demo_only(
    settings: None, client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(StaffError, match="need GLASSBOX_ENV=demo"):
        create_demo_accounts(engine, KEY, Environment.PRODUCTION)
    monkeypatch.chdir(CONFIGS.parent)
    monkeypatch.setenv("GLASSBOX_ENV", "production")
    assert "need GLASSBOX_ENV=demo" in run("staff", "demo", code=1)
    assert sign_in(client, "admin", DEMO_PASSWORD).status_code == 401

    monkeypatch.setenv("GLASSBOX_ENV", "demo")
    for _ in range(2):  # A second start finds them.
        assert DEMO_PASSWORD in run("staff", "demo")

    for name, role in DEMO_ACCOUNTS.items():
        assert sign_in(client, name, DEMO_PASSWORD).json()["role"] == role


def test_a_demo_account_does_not_work_when_the_database_is_used_elsewhere(
    client: TestClient, engine: Engine
) -> None:
    create_demo_accounts(engine, KEY, Environment.DEMO)
    token = sign_in(client, "auditor", DEMO_PASSWORD).json()["token"]
    service = client.app.state.service  # type: ignore[attr-defined]
    client.app.state.service = type(service)(**{**vars(service), "demo": False})  # type: ignore[attr-defined]

    assert sign_in(client, "auditor", DEMO_PASSWORD).status_code == 401
    path = f"/v1/decisions/{uuid4()}/explanation"
    assert_problem(client.get(path, headers=bearer(token)), 401, "not_signed_in")


def test_applying_still_needs_no_account(client: TestClient) -> None:
    assert submit(client, LOW_RISK).status_code == 201
