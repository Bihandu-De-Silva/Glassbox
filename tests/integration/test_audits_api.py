"""`/v1/audit`: how a decision came about, computing it again, and the check of the audit log."""

import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from api_helpers import (
    ACCOUNTS,
    AUDIT_KEY,
    BORDERLINE,
    CONFIGS,
    HIGH_RISK,
    LOW_RISK,
    REASON,
    Apply,
    Officer,
    assert_problem,
    bearer,
    reload,
    staff_token,
    submit,
)
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from glassbox.api import create_app, explanations
from glassbox.api.replay import Aspect, replay
from glassbox.audit import verify
from glassbox.cli import app
from glassbox.data.synthetic import generate_customers
from glassbox.domain import AccountHistory, Decision, Explanation, Lane, Month, Role
from glassbox.modeling.bundle import _manifest_json, load_bundle
from glassbox.store import SqlAuditLog

KEY = SecretStr(AUDIT_KEY)
Explain = Callable[..., Explanation]


@pytest.fixture(autouse=True)
def _database_exists(engine: Engine) -> None:
    """Create the tables for every test here."""


class Auditor:
    def __init__(self, client: TestClient, engine: Engine) -> None:
        self._client = client
        self._headers = bearer(staff_token(engine, Role.AUDITOR))

    def get(self, path: str) -> Any:
        answer = self._client.get(f"/v1/audit{path}", headers=self._headers)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def replay(self, decision: Decision) -> dict[str, Any]:
        url = f"/v1/audit/decisions/{decision.id}/replay"
        answer = self._client.post(url, headers=self._headers)
        assert answer.status_code == 200, answer.text
        result: dict[str, Any] = answer.json()
        return result


@pytest.fixture
def auditor(client: TestClient, engine: Engine) -> Auditor:
    return Auditor(client, engine)


def aspects(result: dict[str, Any]) -> set[str]:
    return {difference["aspect"] for difference in result["differences"]}


# How a decision came about


def test_the_record_tells_the_whole_story(auditor: Auditor, anna: Officer, apply: Apply) -> None:
    case = apply(BORDERLINE)
    assert anna.think(case.id, "decline").status_code == 201
    assert anna.decide(case.id, "approve").status_code == 200

    record = auditor.get(f"/decisions/{case.id}")

    assert record["application"]["requested_limit"] == 300_000
    assert len(record["history"]["months"]) == 6
    assert record["probability"] == case.score.probability
    assert record["bundle_id"] == case.score.bundle_id
    assert record["policy_version"] == case.policy_version
    assert record["explanation"]["contributions"]
    steps = [(action["kind"], action["verdict"]) for action in record["actions"]]
    assert steps == [("preliminary", "decline"), ("decision", "approve")]
    assert record["actions"][1]["rationale"] == REASON
    assert [event["type"] for event in record["events"]] == [
        "decision_recorded",
        "explanation_recorded",
        "review_preliminary",
        "state_changed",
        "review_decision",
    ]


def test_a_decision_is_found_by_its_reference(auditor: Auditor, apply: Apply) -> None:
    first, second = apply(LOW_RISK), apply(HIGH_RISK)

    listed = auditor.get("/decisions")

    assert [line["reference"] for line in listed] == [second.reference, first.reference]
    (found,) = auditor.get(f"/decisions?reference={first.reference}")
    assert found["decision_id"] == str(first.id)
    assert auditor.get("/decisions?reference=GBX-0000-0000") == []


def test_an_unknown_decision_is_not_found(client: TestClient, engine: Engine) -> None:
    headers = bearer(staff_token(engine, Role.AUDITOR))
    url = f"/v1/audit/decisions/{uuid4()}"

    assert_problem(client.get(url, headers=headers), 404, "decision_not_found")
    assert_problem(client.post(f"{url}/replay", headers=headers), 404, "decision_not_found")


# Replay


@pytest.mark.oversight
def test_a_hundred_decisions_match(
    client: TestClient,
    engine: Engine,
    settings: None,
    bundle: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invented customers of all kinds, not only the few sample accounts."""
    accounts = {f"SAMPLE-{number:02}": history for number, history in enumerate(histories(100))}
    state = client.app.state  # type: ignore[attr-defined]
    monkeypatch.setattr(state, "service", replace(state.service, accounts=accounts))
    # The search for alternatives takes long and is not part of a replay.
    monkeypatch.setattr(explanations, "explain_case", without_search(explanations.explain_case))

    outcomes, lanes = [], set()
    for account in accounts:
        answer = submit(client, {"account_id": account, "requested_limit": 60_000})
        assert answer.status_code == 201, answer.text
        decision = reload(engine, answer.json()["reference"])
        result = replay(engine, KEY, bundle.parent, decision.id, by="test")
        assert result is not None
        outcomes.append(result.outcome)
        lanes.add(decision.lane)

    assert outcomes == ["match"] * 100
    assert len(lanes) == 3
    with Session(engine) as session:
        assert verify(SqlAuditLog(session), KEY).broken is None


def without_search(explain: Explain) -> Explain:
    return lambda raw, bundle, score, _: explain(raw, bundle, score, Lane.AUTO_APPROVE)


def histories(number: int) -> list[AccountHistory]:
    customers = generate_customers(number * 2, seed=7)
    status = ["PAY_0", *(f"PAY_{month}" for month in range(2, 7))]
    found = []
    for row in customers.to_dict("records"):
        months = tuple(
            Month(
                bill=max(0.0, float(row[f"BILL_AMT{month}"])),
                payment=float(row[f"PAY_AMT{month}"]),
                months_late=float(max(0, row[status[month - 1]])),
            )
            for month in range(1, 7)
        )
        found.append(AccountHistory(current_limit=float(row["LIMIT_BAL"]), months=months))
    return found[:number]


def test_replays_of_a_decided_case_match_and_are_recorded(
    auditor: Auditor, anna: Officer, apply: Apply, engine: Engine
) -> None:
    """What people did afterwards does not change what the system did."""
    case = apply(HIGH_RISK)
    assert anna.decide(case.id, "decline").status_code == 200

    result = auditor.replay(case)

    assert (result["outcome"], result["differences"], result["obstacle"]) == ("match", [], None)
    record = auditor.get(f"/decisions/{case.id}")
    assert record["events"][-1]["type"] == "decision_replayed"
    assert auditor.get("/verify")["passed"] is True


def alter(engine: Engine, table: str, change: str) -> None:
    with engine.begin() as connection:
        connection.execute(text(f"UPDATE {table} SET {change}"))  # noqa: S608


def test_an_altered_probability_is_found(auditor: Auditor, apply: Apply, engine: Engine) -> None:
    case = apply(HIGH_RISK)
    alter(engine, "decisions", "probability = 0.5")

    result = auditor.replay(case)

    assert result["outcome"] == "mismatch"
    assert aspects(result) == {Aspect.STORED_RECORD, Aspect.PROBABILITY}
    (shown,) = [entry for entry in result["differences"] if entry["aspect"] == "probability"]
    assert shown["recorded"] == "0.500000"
    assert shown["computed"] == f"{case.score.probability:.6f}"


def test_an_altered_input_is_found_even_if_the_result_stays_the_same(
    auditor: Auditor, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    alter(engine, "applications", "submitted = json_set(submitted, '$.requested_limit', 61235.5)")

    result = auditor.replay(case)

    assert result["outcome"] == "mismatch"
    assert aspects(result) == {Aspect.STORED_RECORD}


def test_an_altered_history_leads_to_another_result(
    auditor: Auditor, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE applications SET account_history = :other"),
            {"other": ACCOUNTS["SAMPLE-01"].model_dump_json()},
        )

    found = aspects(auditor.replay(case))

    assert {Aspect.STORED_RECORD, Aspect.PROBABILITY, Aspect.LANE} <= found


def test_altered_reasons_are_found(auditor: Auditor, apply: Apply, engine: Engine) -> None:
    case = apply(HIGH_RISK)
    alter(engine, "explanations", "reasons = '[]'")

    assert aspects(auditor.replay(case)) == {Aspect.STORED_REASONS, Aspect.REASONS}


def make_another_bundle(source: Path, target: Path) -> None:
    """Copy a bundle and calibrate it differently, as if another model had been promoted."""
    shutil.copytree(source, target)
    calibrator = json.loads((target / "calibrator.json").read_text())
    content = json.dumps(calibrator | {"intercept": calibrator["intercept"] + 0.2}).encode()
    (target / "calibrator.json").write_bytes(content)
    manifest = load_bundle(source).manifest
    files = dict(manifest.files) | {"calibrator.json": sha256(content).hexdigest()}
    changed = manifest.model_copy(update={"bundle_id": target.name, "files": files})
    (target / "manifest.json").write_bytes(_manifest_json(changed))


def test_a_decision_of_an_older_bundle_is_replayed_with_that_one(
    client: TestClient,
    engine: Engine,
    apply: Apply,
    settings: None,
    bundle: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = apply(HIGH_RISK)
    folder = tmp_path / "bundles"
    shutil.copytree(bundle, folder / bundle.name)
    newer = folder / "newer"
    make_another_bundle(bundle, newer)
    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", str(folder))
    monkeypatch.setenv("GLASSBOX_BUNDLE_ID", "newer")

    with TestClient(create_app(CONFIGS)) as later:
        assert later.app.state.service.bundle.manifest.bundle_id == "newer"  # type: ignore[attr-defined]
        auditor = Auditor(later, engine)
        assert auditor.replay(case)["outcome"] == "match"
        answer = submit(later, HIGH_RISK)
        decided_later = reload(engine, answer.json()["reference"])
        assert decided_later.score.bundle_id == "newer"
        assert decided_later.score.probability != case.score.probability
        assert auditor.replay(decided_later)["outcome"] == "match"


def test_without_the_bundle_there_is_no_mismatch(
    client: TestClient, engine: Engine, apply: Apply, bundle: Path, tmp_path: Path
) -> None:
    case = apply(HIGH_RISK)

    result = replay(engine, KEY, tmp_path / "nothing", case.id, by="test")
    assert result is not None
    assert (result.outcome, result.obstacle) == ("not_possible", "bundle_missing")

    shutil.copytree(bundle, tmp_path / "bundles" / bundle.name)
    model = tmp_path / "bundles" / bundle.name / "model.txt"
    model.write_bytes(model.read_bytes() + b"\n")
    result = replay(engine, KEY, tmp_path / "bundles", case.id, by="test")
    assert result is not None
    assert (result.outcome, result.obstacle) == ("not_possible", "bundle_changed")
    assert result.differences == []


def test_an_erased_application_cannot_be_replayed(
    auditor: Auditor, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM explanations"))
        connection.execute(text("DELETE FROM applications"))

    result = auditor.replay(case)

    assert (result["outcome"], result["obstacle"]) == ("not_possible", "erased")
    record = auditor.get(f"/decisions/{case.id}")
    assert (record["application"], record["history"], record["explanation"]) == (None, None, None)


# The audit log


def test_the_check_names_the_first_broken_entry(
    auditor: Auditor, apply: Apply, engine: Engine
) -> None:
    apply(HIGH_RISK)
    before = auditor.get("/verify")
    assert before["passed"] is True
    assert before["broken"] is None
    assert len(before["last_hash"]) == 64

    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER audit_events_no_update"))
        connection.execute(text("UPDATE audit_events SET type = 'other' WHERE sequence = 2"))

    after = auditor.get("/verify")
    assert after["passed"] is False
    assert (after["checked"], after["broken"]["sequence"]) == (1, 2)


# The command


def test_the_command_replays_too(apply: Apply, engine: Engine, settings: None) -> None:
    case = apply(HIGH_RISK)

    def run(decision_id: object) -> tuple[int, str]:
        result = CliRunner().invoke(app, ["replay", str(decision_id), "--configs", str(CONFIGS)])
        return result.exit_code, result.output

    assert run(case.id) == (0, f"match: decided with {case.score.bundle_id}\n")
    code, output = run(uuid4())
    assert code == 1
    assert "no decision with this id" in output

    alter(engine, "decisions", "probability = 0.5")
    code, output = run(case.id)
    assert code == 1
    assert "probability: recorded 0.500000, computed 0." in output
    assert "stored_record: not what the audit log recorded" in output

    with engine.begin() as connection:
        connection.execute(text("DELETE FROM explanations"))
        connection.execute(text("DELETE FROM applications"))
    code, output = run(case.id)
    assert code == 2
    assert "It cannot be replayed: the application has been erased." in output
