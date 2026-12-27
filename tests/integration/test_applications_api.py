"""`POST /v1/applications` on a temporary database, with a small model trained for these tests."""

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from glassbox.api import applications as endpoint
from glassbox.api import create_app
from glassbox.audit import verify
from glassbox.cli import app as command_line
from glassbox.config import ConfigError, load_feature_registry, load_model_settings
from glassbox.data.synthetic import generate_applications
from glassbox.domain import Application, CaseState, Lane
from glassbox.modeling.bundle import BundleError, CreditModel, Provenance, write_bundle
from glassbox.modeling.train import train
from glassbox.store import SqlAuditLog, create_database_engine, get_application, get_decision

ROOT = Path(__file__).parents[2]
CONFIGS = ROOT / "configs"
AUDIT_KEY = "the-key-of-this-test-and-of-nothing-else"

LOW_RISK = {
    "contract_type": "cash",
    "requested_amount": 50_000,
    "annuity": 4_000,
    "income": 400_000,
    "goods_price": 50_000,
    "years_employed": 20,
}
HIGH_RISK = {
    "contract_type": "cash",
    "requested_amount": 1_500_000,
    "annuity": 90_000,
    "income": 61_234.56,
    "goods_price": 900_000,
    "years_employed": 0.1,
}


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    registry = load_feature_registry(CONFIGS / "features.yaml")
    applications = generate_applications(rows=3_000, seed=0)
    trained = train(applications, registry, load_model_settings(CONFIGS / "model.yaml"))
    return write_bundle(
        tmp_path_factory.mktemp("bundles"),
        model=trained.model,
        registry_yaml=(CONFIGS / "features.yaml").read_bytes(),
        policy_yaml=(CONFIGS / "policy.yaml").read_bytes(),
        metrics=trained.metrics,
        reference_stats=trained.reference_stats,
        provenance=Provenance(
            created_at=datetime(2027, 2, 14, tzinfo=UTC),
            git_sha="a1b2c3d" + "0" * 33,
            uncommitted_changes=False,
            data_sha256="0" * 64,
            versions={"python": "3.12"},
        ),
    )


@pytest.fixture
def database(tmp_path: Path) -> Path:
    return tmp_path / "test.sqlite3"


@pytest.fixture(autouse=True)
def settings(bundle: Path, database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", AUDIT_KEY)
    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", str(bundle.parent))
    monkeypatch.setenv("GLASSBOX_DATABASE_URL", f"sqlite:///{database.as_posix()}")
    monkeypatch.delenv("GLASSBOX_BUNDLE_ID", raising=False)


@pytest.fixture
def engine(database: Path) -> Iterator[Engine]:
    config = Config(toml_file=ROOT / "pyproject.toml")
    config.attributes["database_url"] = f"sqlite:///{database.as_posix()}"
    command.upgrade(config, "head")
    engine = create_database_engine(config.attributes["database_url"])
    yield engine
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(CONFIGS), raise_server_exceptions=False) as client:
        yield client


def submit(client: TestClient, body: Any, key: str | None = None) -> Response:
    headers = {"Idempotency-Key": key or str(uuid4()), "Content-Type": "application/json"}
    return client.post("/v1/applications", content=json.dumps(body), headers=headers)


def counts(engine: Engine) -> dict[str, int]:
    tables = ("applications", "decisions", "audit_events")
    with engine.connect() as connection:
        return {
            table: connection.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
            for table in tables
        }


def rows(number: int) -> dict[str, int]:
    return {"applications": number, "decisions": number, "audit_events": number}


def assert_problem(response: Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    problem: dict[str, Any] = response.json()
    assert problem["status"] == status
    assert problem["code"] == code
    assert problem["detail"]
    return problem


# Accept, decide and record


@pytest.mark.parametrize(
    ("body", "status", "lane", "state"),
    [
        (LOW_RISK, "approved", Lane.AUTO_APPROVE, CaseState.FINAL_APPROVED),
        (HIGH_RISK, "in_review", Lane.DECLINE_PROPOSED, CaseState.IN_REVIEW),
    ],
)
def test_application_is_decided_and_recorded(
    client: TestClient,
    engine: Engine,
    bundle: Path,
    body: dict[str, Any],
    status: str,
    lane: Lane,
    state: CaseState,
) -> None:
    response = submit(client, body)

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    answer = response.json()
    assert answer.keys() == {"reference", "access_code", "status"}
    assert re.fullmatch("GBX-[2-9A-Z]{4}-[2-9A-Z]{4}", answer["reference"])
    assert answer["status"] == status

    assert counts(engine) == rows(1)
    with Session(engine) as session:
        assert get_application(session, answer["reference"]) == Application.model_validate(body)
        decision = get_decision(session, answer["reference"])
        assert decision is not None
        assert (decision.lane, decision.state) == (lane, state)
        assert decision.score.bundle_id == bundle.name
        assert decision.policy_version == "provisional-1"
        log = SqlAuditLog(session)
        assert verify(log, SecretStr(AUDIT_KEY)).broken is None
        ((_, event),) = log.events()
    assert event is not None
    assert (event.type, event.decision_id) == ("decision_recorded", decision.id)


def test_facts_that_were_not_stated_are_accepted(client: TestClient, engine: Engine) -> None:
    optional = ("goods_price", "years_employed")
    body = {name: value for name, value in LOW_RISK.items() if name not in optional}

    assert submit(client, body).status_code == 201
    assert counts(engine) == rows(1)


def test_only_a_hash_of_the_access_code_is_stored(
    client: TestClient, engine: Engine, database: Path
) -> None:
    key = str(uuid4())
    code = submit(client, LOW_RISK, key).json()["access_code"]

    assert re.fullmatch("[A-Z2-7]{32}", code)  # 32 characters of 5 bits are 160 bits.
    with engine.connect() as connection:
        stored = connection.scalar(text("SELECT access_code_hash FROM applications"))
    assert stored.startswith("$argon2id$")
    assert PasswordHasher().verify(stored, code)
    # The newest rows are still in the write-ahead log.
    files = database.read_bytes() + database.with_name(f"{database.name}-wal").read_bytes()
    assert stored.encode() in files
    for secret in (code, key, key.replace("-", "")):
        assert secret.encode() not in files


def test_a_reference_that_is_taken_is_replaced(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    references = iter(["GBX-AAAA-AAAA", "GBX-AAAA-AAAA", "GBX-BBBB-BBBB"])
    monkeypatch.setattr(endpoint, "new_reference", lambda: next(references))

    answers = [submit(client, LOW_RISK).json()["reference"] for _ in range(2)]

    assert answers == ["GBX-AAAA-AAAA", "GBX-BBBB-BBBB"]
    assert counts(engine) == rows(2)


# Invalid input


@pytest.fixture
def scoring_fails_the_test(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object) -> None:
        pytest.fail("the model was called")

    monkeypatch.setattr(CreditModel, "predict", refuse)


@pytest.mark.usefixtures("scoring_fails_the_test")
@pytest.mark.parametrize(
    ("changes", "code", "fields"),
    [
        ({"income": None}, "float_type", {"income"}),
        ({"income": 0}, "greater_than", {"income"}),
        ({"income": True}, "float_type", {"income"}),
        ({"income": "61234.56"}, "float_type", {"income"}),
        ({"contract_type": "mortgage"}, "enum", {"contract_type"}),
        ({"years_employed": -1}, "greater_than_equal", {"years_employed"}),
        ({"gender": "F"}, "extra_forbidden", {"gender"}),
        ({"\ud800": 1}, "string_unicode", {"body"}),  # Text that UTF-8 cannot express
        ({"years_employed": 60.01}, "out_of_range", {"years_employed"}),
        ({"annuity": 400_000 * 5.01}, "out_of_range", {"annuity", "income"}),
        # Too large for a number, which must not pass as a value that was not stated
        (
            {"requested_amount": 1e300, "goods_price": 1e-300},
            "out_of_range",
            {"requested_amount", "goods_price", "income"},
        ),
    ],
)
def test_invalid_field_is_named_and_nothing_is_scored_or_stored(
    client: TestClient, engine: Engine, changes: dict[str, Any], code: str, fields: set[str]
) -> None:
    problem = assert_problem(submit(client, LOW_RISK | changes), 422, "invalid_request")

    assert {error["field"] for error in problem["errors"]} == fields
    assert {error["code"] for error in problem["errors"]} == {code}
    assert all(error["detail"] for error in problem["errors"])
    assert counts(engine) == rows(0)


@pytest.mark.usefixtures("scoring_fails_the_test")
@pytest.mark.parametrize("content", ["{", "[]", "", '{"income": NaN}', '{"income": 1e999}'])
def test_unusable_body_is_refused(client: TestClient, engine: Engine, content: str) -> None:
    headers = {"Idempotency-Key": str(uuid4()), "Content-Type": "application/json"}
    response = client.post("/v1/applications", content=content, headers=headers)

    assert assert_problem(response, 422, "invalid_request")["errors"]
    assert counts(engine) == rows(0)


@pytest.mark.parametrize(
    "headers",
    [{}, {"Idempotency-Key": "1"}, {"Idempotency-Key": "5b2f0b1e-1b1a-11f1-8de9-0242ac120002"}],
    ids=["missing", "easy to guess", "made from the time"],
)
def test_random_idempotency_key_is_required(
    client: TestClient, engine: Engine, headers: dict[str, str]
) -> None:
    response = client.post("/v1/applications", json=LOW_RISK, headers=headers)

    (error,) = assert_problem(response, 422, "invalid_request")["errors"]
    assert error["field"] == "Idempotency-Key"
    assert counts(engine) == rows(0)


# Repeated requests


def test_same_key_and_body_give_the_same_result(client: TestClient, engine: Engine) -> None:
    key = str(uuid4())
    first = submit(client, LOW_RISK, key)
    second = submit(client, LOW_RISK | {"income": 400_000.0}, key.upper())

    assert (first.status_code, second.status_code) == (201, 201)
    assert second.json() == first.json()
    assert counts(engine) == rows(1)


def test_same_result_also_after_a_person_has_decided(client: TestClient, engine: Engine) -> None:
    key = str(uuid4())
    first = submit(client, HIGH_RISK, key)
    with engine.begin() as connection:
        change = "UPDATE decisions SET state = 'final_declined', reviewer_id = 'officer'"
        connection.execute(text(change))

    assert submit(client, HIGH_RISK, key).json() == first.json()


def test_same_key_with_another_body_is_a_conflict(client: TestClient, engine: Engine) -> None:
    key = str(uuid4())
    answer = submit(client, LOW_RISK, key).json()

    problem = assert_problem(
        submit(client, LOW_RISK | {"income": 400_001}, key), 409, "idempotency_key_reused"
    )
    assert answer["reference"] not in json.dumps(problem)
    assert counts(engine) == rows(1)


def test_same_request_sent_at_once_is_recorded_once(client: TestClient, engine: Engine) -> None:
    key = str(uuid4())
    with ThreadPoolExecutor(8) as pool:
        responses = list(pool.map(lambda _: submit(client, LOW_RISK, key), range(8)))

    assert {response.status_code for response in responses} == {201}
    assert len({response.text for response in responses}) == 1
    assert counts(engine) == rows(1)


def test_applications_sent_at_once_are_all_recorded(client: TestClient, engine: Engine) -> None:
    with ThreadPoolExecutor(8) as pool:
        responses = list(pool.map(lambda _: submit(client, LOW_RISK), range(16)))

    assert {response.status_code for response in responses} == {201}
    assert counts(engine) == rows(16)
    with Session(engine) as session:
        assert verify(SqlAuditLog(session), SecretStr(AUDIT_KEY)).broken is None


# Failures


def refuse_in_code(_: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("no audit log")

    monkeypatch.setattr(endpoint, "append", fail)


def refuse_in_database(engine: Engine, _: pytest.MonkeyPatch) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TRIGGER no_events BEFORE INSERT ON audit_events"
                " BEGIN SELECT RAISE(ABORT, 'refused'); END"
            )
        )


@pytest.mark.parametrize("break_audit", [refuse_in_code, refuse_in_database])
def test_failed_audit_write_leaves_no_application_and_no_decision(
    client: TestClient,
    engine: Engine,
    break_audit: Callable[[Engine, pytest.MonkeyPatch], None],
) -> None:
    key = str(uuid4())
    with pytest.MonkeyPatch.context() as patch:
        break_audit(engine, patch)
        response = submit(client, HIGH_RISK, key)

    assert_problem(response, 500, "internal_error")
    assert counts(engine) == rows(0)

    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER IF EXISTS no_events"))
    assert submit(client, HIGH_RISK, key).status_code == 201


def test_missing_tables_give_503(client: TestClient) -> None:
    assert_problem(submit(client, LOW_RISK), 503, "database_unavailable")


def test_unreadable_database_gives_503(client: TestClient, database: Path) -> None:
    database.write_bytes(b"this is not a database " * 100)

    assert_problem(submit(client, LOW_RISK), 503, "database_unavailable")


def test_database_that_stays_locked_gives_503_and_no_decision(
    client: TestClient, engine: Engine, database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_decision = endpoint.add_decision

    def without_waiting(session: Session, *arguments: Any) -> None:
        session.connection().connection.execute("PRAGMA busy_timeout = 0")
        add_decision(session, *arguments)

    monkeypatch.setattr(endpoint, "add_decision", without_waiting)
    other = sqlite3.connect(database, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    response = submit(client, LOW_RISK)
    other.close()

    assert_problem(response, 503, "database_unavailable")
    assert counts(engine) == rows(0)


def test_logs_and_errors_do_not_repeat_what_was_submitted(
    client: TestClient, engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with pytest.MonkeyPatch.context() as patch:
        refuse_in_database(engine, patch)
        failed = submit(client, HIGH_RISK)
    invalid = submit(client, HIGH_RISK | {"income": "61234.56"})

    assert "refused" in caplog.text
    for output in (caplog.text, failed.text, invalid.text):
        assert "61234" not in output


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [
        ("GET", "/v1/nothing", 404, "not_found"),
        ("GET", "/v1/applications", 405, "method_not_allowed"),
    ],
)
def test_every_error_is_a_problem(
    client: TestClient, method: str, path: str, status: int, code: str
) -> None:
    assert_problem(client.request(method, path), status, code)


# Start


def start() -> None:
    with TestClient(create_app(CONFIGS)):
        pass


def copy_of(bundle: Path, folder: Path) -> Path:
    folder.mkdir(parents=True)
    for file in bundle.iterdir():
        (folder / file.name).write_bytes(file.read_bytes())
    return folder


def test_service_does_not_start_without_a_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", str(tmp_path / "nowhere"))

    with pytest.raises(BundleError, match="no bundle"):
        start()


def test_service_does_not_start_with_a_changed_bundle(
    bundle: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    changed = copy_of(bundle, tmp_path / "bundles" / bundle.name)
    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", str(changed.parent))
    start()
    model = bytearray((changed / "model.txt").read_bytes())
    model[len(model) // 2] ^= 1
    (changed / "model.txt").write_bytes(model)

    with pytest.raises(BundleError, match="does not match its hash"):
        start()


def test_service_asks_which_of_several_bundles_to_use(
    bundle: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("first", "second"):
        copy_of(bundle, tmp_path / "bundles" / name)
    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", str(tmp_path / "bundles"))

    with pytest.raises(BundleError, match="GLASSBOX_BUNDLE_ID to one of first, second"):
        start()
    monkeypatch.setenv("GLASSBOX_BUNDLE_ID", "second")
    start()
    monkeypatch.setenv("GLASSBOX_BUNDLE_ID", "../bundles/second")
    with pytest.raises(BundleError, match="no bundle with the name"):
        start()


def test_service_does_not_start_without_an_audit_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GLASSBOX_AUDIT_KEY")
    monkeypatch.chdir(CONFIGS)  # Away from a `.env` in the project folder

    with pytest.raises(ConfigError, match="GLASSBOX_AUDIT_KEY"):
        start()


# The contract


def test_committed_openapi_file_is_up_to_date(tmp_path: Path) -> None:
    written = tmp_path / "openapi.json"
    result = CliRunner().invoke(command_line, ["openapi", "--out", str(written)])

    assert result.exit_code == 0
    committed = (ROOT / "docs" / "openapi.json").read_text(encoding="utf-8")
    assert written.read_text(encoding="utf-8") == committed, "run `uv run glassbox openapi`"


def test_openapi_file_that_cannot_be_written_is_reported(tmp_path: Path) -> None:
    result = CliRunner().invoke(command_line, ["openapi", "--out", str(tmp_path / "no" / "file")])

    assert result.exit_code == 1
    assert "cannot be written" in result.output


def test_answer_has_no_room_for_internal_values() -> None:
    schema = create_app(CONFIGS).openapi()
    answer = schema["components"]["schemas"]["Submission"]

    assert answer["properties"].keys() == {"reference", "access_code", "status"}
    assert answer["additionalProperties"] is False
    assert schema["components"]["schemas"]["SubmissionStatus"]["enum"] == ["approved", "in_review"]
    names = json.dumps(schema).lower()
    for internal in ("probability", "threshold", "t_low", "t_high", *Lane):
        assert internal not in names


def test_unique_rules_of_the_database_hold(client: TestClient, engine: Engine) -> None:
    submit(client, LOW_RISK)
    copy = (
        "INSERT INTO applications SELECT 'GBX-CCCC-CCCC', submitted, access_code_hash,"
        " created_at, idempotency_key_hash FROM applications"
    )
    with (
        engine.connect() as connection,
        pytest.raises(IntegrityError, match="idempotency_key_hash"),
    ):
        connection.execute(text(copy))
