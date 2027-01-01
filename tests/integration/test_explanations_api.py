"""`GET /v1/decisions/{id}/explanation`: who sees what, and what happens when the search fails."""

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_helpers import (
    ACCOUNTS,
    AUDIT_KEY,
    HIGH_RISK,
    LOW_RISK,
    assert_problem,
    bearer,
    staff_token,
    submit,
)
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from glassbox.api.tokens import create_token
from glassbox.audit import verify
from glassbox.domain import Decision, ReasonCode, Role
from glassbox.explain import case
from glassbox.store import SqlAuditLog, get_decision, get_explanation

SECRET = SecretStr(AUDIT_KEY)
APPLICANT_FIELDS = {
    "reference",
    "status",
    "decided_by",
    "reasons",
    "alternatives",
    "search",
    "can_contest",
}


@pytest.fixture(autouse=True)
def _database_exists(engine: Engine) -> None:
    """Create the tables for every test here."""


def token(subject: str) -> str:
    return create_token(SECRET, subject, datetime.now(UTC))


def explain(client: TestClient, decision_id: object, token: str, lang: str = "en") -> Response:
    headers = {"Authorization": f"Bearer {token}"}
    return client.get(f"/v1/decisions/{decision_id}/explanation?lang={lang}", headers=headers)


def decide(engine: Engine, reference: str, state: str) -> None:
    """Stand in for the officer, and go through the states before this one."""
    way = {
        "in_review": [],
        "final_approved": ["final_approved"],
        "final_declined": ["final_declined"],
        "contested": ["final_declined", "contested"],
        "final_upheld": ["final_declined", "contested", "final_upheld"],
    }
    contest = {
        "contested": "INSERT INTO contests (decision_id, statement, state, first_officer,"
        " created_at) SELECT id, '', 'waiting', reviewer_id, created_at FROM decisions"
        " WHERE reference = :r",
        "final_upheld": "UPDATE contests SET state = 'upheld', second_officer = 'o-2',"
        " decided_at = created_at",
    }
    with engine.begin() as connection:
        for step in way[state]:
            if step in contest:
                connection.execute(text(contest[step]), {"r": reference})
            connection.execute(
                text("UPDATE decisions SET state = :s, reviewer_id = 'o-1' WHERE reference = :r"),
                {"s": step, "r": reference},
            )


def apply(client: TestClient, engine: Engine, body: dict[str, Any]) -> Decision:
    answer = submit(client, body)
    assert answer.status_code == 201
    with Session(engine) as session:
        decision = get_decision(session, answer.json()["reference"])
    assert decision is not None
    return decision


@pytest.fixture
def declined(client: TestClient, engine: Engine) -> Decision:
    """An application that the system proposed to decline and an officer declined."""
    decision = apply(client, engine, HIGH_RISK)
    decide(engine, decision.reference, "final_declined")
    return decision


# What an applicant sees


def test_applicant_reads_the_reasons_of_a_final_decline(
    client: TestClient, declined: Decision
) -> None:
    response = explain(client, declined.id, token(declined.reference))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    answer = response.json()
    assert answer.keys() == APPLICANT_FIELDS
    assert (answer["reference"], answer["status"]) == (declined.reference, "not_approved")
    assert (answer["decided_by"], answer["can_contest"]) == ("person", True)
    assert 1 <= len(answer["reasons"]) <= 4
    assert all(reason.keys() == {"code", "text"} for reason in answer["reasons"])
    assert len(answer["alternatives"]) <= 3
    assert bool(answer["alternatives"]) == (answer["search"] == "found")
    for alternative in answer["alternatives"]:
        assert alternative["note"] == "other_details_unchanged"
        assert set(alternative["changes"]) <= {"latest_payment", "months_late"}
        assert all(change.keys() == {"from", "to"} for change in alternative["changes"].values())


def test_applicant_view_tells_nothing_about_the_model(
    client: TestClient, declined: Decision
) -> None:
    answer = explain(client, declined.id, token(declined.reference)).text

    for secret in ("probability", "threshold", "lane", "decline_proposed", "contribution", "flag"):
        assert secret not in answer
    assert str(declined.score.probability) not in answer
    for currency in "€$£¥":
        assert currency not in answer


@pytest.mark.parametrize("state", ["in_review", "contested"])
def test_applicant_gets_no_explanation_before_a_person_has_decided(
    client: TestClient, engine: Engine, state: str
) -> None:
    decision = apply(client, engine, HIGH_RISK)
    decide(engine, decision.reference, state)

    response = explain(client, decision.id, token(decision.reference))

    detail = assert_problem(response, 409, "decision_not_final")["detail"]
    assert "declin" not in detail
    assert not any(code in response.text for code in ReasonCode)


def test_an_approval_needs_no_reasons(client: TestClient, engine: Engine) -> None:
    by_system = apply(client, engine, LOW_RISK)
    by_person = apply(client, engine, HIGH_RISK)
    decide(engine, by_person.reference, "final_approved")

    for decision, decided_by in ((by_system, "system"), (by_person, "person")):
        answer = explain(client, decision.id, token(decision.reference)).json()
        assert (answer["status"], answer["decided_by"]) == ("approved", decided_by)
        assert answer["reasons"] == answer["alternatives"] == []
        assert (answer["search"], answer["can_contest"]) == ("not_needed", False)


def test_an_upheld_decision_cannot_be_contested_again(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    decide(engine, declined.reference, "final_upheld")

    answer = explain(client, declined.id, token(declined.reference)).json()

    assert (answer["status"], answer["can_contest"]) == ("not_approved", False)


def test_reasons_come_in_both_languages(client: TestClient, declined: Decision) -> None:
    english, german = (
        explain(client, declined.id, token(declined.reference), lang).json()["reasons"]
        for lang in ("en", "de")
    )

    assert [reason["code"] for reason in english] == [reason["code"] for reason in german]
    assert all(e["text"] != g["text"] for e, g in zip(english, german, strict=True))


def test_status_names_the_decision(client: TestClient, declined: Decision) -> None:
    headers = {"Authorization": f"Bearer {token(declined.reference)}"}
    answer = client.get(f"/v1/applications/{declined.reference}", headers=headers).json()

    assert UUID(answer["decision_id"]) == declined.id


# Who may ask


def test_another_applicant_learns_nothing(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    other = apply(client, engine, LOW_RISK)

    foreign = explain(client, declined.id, token(other.reference))
    unknown = explain(client, uuid4(), token(other.reference))

    assert_problem(foreign, 404, "decision_not_found")
    assert foreign.text == unknown.text


def test_an_administrator_sees_no_case(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    answer = explain(client, declined.id, staff_token(engine, Role.ADMIN))

    assert_problem(answer, 403, "not_permitted")


def test_no_token_and_an_expired_one_are_refused(client: TestClient, declined: Decision) -> None:
    expired = create_token(SECRET, declined.reference, datetime.now(UTC) - timedelta(hours=1))

    for bad in ("", expired):
        assert_problem(explain(client, declined.id, bad), 401, "not_signed_in")


@pytest.mark.parametrize(("decision_id", "lang"), [("7", "en"), (uuid4(), "fr")])
def test_a_wrong_id_or_language_is_refused(
    client: TestClient, decision_id: object, lang: str
) -> None:
    assert_problem(explain(client, decision_id, token("x"), lang), 422, "invalid_request")


def test_a_staff_token_opens_no_endpoint_of_the_applicant(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    headers = bearer(staff_token(engine))

    answer = client.get(f"/v1/applications/{declined.reference}", headers=headers)

    assert_problem(answer, 403, "not_permitted")


# What the staff sees


@pytest.mark.parametrize("role", [Role.OFFICER, Role.AUDITOR])
def test_staff_sees_the_details_before_the_decision_is_final(
    client: TestClient, engine: Engine, role: Role
) -> None:
    decision = apply(client, engine, HIGH_RISK)

    answer = explain(client, decision.id, staff_token(engine, role)).json()

    assert answer.keys() == {
        "reference",
        "state",
        "lane",
        "probability",
        "flags",
        "bundle_id",
        "policy_version",
        "reasons",
        "alternatives",
        "search",
        "base",
        "contributions",
        "latest_status_decides",
    }
    assert (answer["state"], answer["lane"]) == ("in_review", "decline_proposed")
    assert answer["probability"] == decision.score.probability
    sizes = [abs(entry["log_odds"]) for entry in answer["contributions"]]
    assert len(sizes) == 15
    assert sizes == sorted(sizes, reverse=True)
    with Session(engine) as session:
        stored = get_explanation(session, decision.reference)
    assert stored is not None
    total = answer["base"] + sum(entry["log_odds"] for entry in answer["contributions"])
    assert total == pytest.approx(stored.contributions.raw_score)


# Creating and keeping it


def events(engine: Engine) -> list[str]:
    with Session(engine) as session:
        assert verify(SqlAuditLog(session), SECRET).broken is None
        return [event.type for _, event in SqlAuditLog(session).events() if event]


def test_explanation_is_created_once_and_recorded(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    answers = {explain(client, declined.id, token(declined.reference)).text for _ in range(3)}

    assert len(answers) == 1
    assert events(engine) == ["decision_recorded", "explanation_recorded"]


def test_a_missing_explanation_is_created_when_somebody_asks(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    before = explain(client, declined.id, token(declined.reference)).json()
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM explanations"))

    assert explain(client, declined.id, token(declined.reference)).json() == before
    assert events(engine).count("explanation_recorded") == 2


def test_another_bundle_does_not_explain_a_decision_it_did_not_make(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM explanations"))
        connection.execute(text("UPDATE decisions SET bundle_id = 'earlier'"))

    answer = explain(client, declined.id, token(declined.reference))

    assert_problem(answer, 404, "explanation_not_kept")


def test_erasing_an_application_erases_its_explanation(
    client: TestClient, engine: Engine, declined: Decision
) -> None:
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM applications"))
        assert connection.scalar(text("SELECT count(*) FROM explanations")) == 0

    answer = explain(client, declined.id, staff_token(engine, Role.AUDITOR))

    assert_problem(answer, 404, "explanation_not_kept")
    assert events(engine) == ["decision_recorded", "explanation_recorded"]


# The decision never depends on it


def test_a_failed_search_leaves_the_decision_and_the_reasons(
    client: TestClient,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    usual = apply(client, engine, HIGH_RISK)

    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("payment of 4711")

    monkeypatch.setattr(case, "find_alternatives", fail)
    decision = apply(client, engine, HIGH_RISK)
    decide(engine, decision.reference, "final_declined")
    answer = explain(client, decision.id, token(decision.reference)).json()

    assert (decision.lane, decision.state) == (usual.lane, usual.state)
    assert decision.score == usual.score
    assert (answer["search"], answer["alternatives"]) == ("unavailable", [])
    assert answer["reasons"]
    assert "RuntimeError" in caplog.text
    assert "4711" not in caplog.text


def test_a_slow_search_is_kept_apart_from_one_that_found_nothing(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    search = case.find_alternatives

    def without_time(*arguments: Any) -> Any:
        return search(*arguments, seconds=0)

    monkeypatch.setattr(case, "find_alternatives", without_time)
    decision = apply(client, engine, HIGH_RISK)
    decide(engine, decision.reference, "final_declined")

    answer = explain(client, decision.id, token(decision.reference)).json()

    assert (answer["search"], answer["alternatives"]) == ("none_found_in_time", [])


def test_a_decision_stands_when_it_cannot_be_explained(
    client: TestClient, engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR)
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TRIGGER no_explanation BEFORE INSERT ON explanations"
                " BEGIN SELECT RAISE(ABORT, 'refused'); END"
            )
        )

    decision = apply(client, engine, LOW_RISK)

    assert events(engine) == ["decision_recorded"]
    assert "could not be explained yet" in caplog.text
    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER no_explanation"))
    answer = explain(client, decision.id, token(decision.reference))
    assert answer.json()["status"] == "approved"


def test_a_decision_with_reasons_is_fast(client: TestClient, engine: Engine) -> None:
    """Print the 95th percentile, for the target of 0.5 seconds in spec section 3.

    `pytest -s` shows it. The limit here is wider, because coverage and other tests slow it down.
    """
    bodies = [{"account_id": name, "requested_limit": 60_000} for name in ACCOUNTS] * 3
    times = []
    for body in bodies:
        started = time.perf_counter()
        reference = submit(client, body).json()["reference"]
        times.append(time.perf_counter() - started)
        with Session(engine) as session:
            assert get_explanation(session, reference) is not None

    slow = sorted(times)[int(0.95 * len(times))]
    print(f"95th percentile: {slow * 1000:.0f} ms")
    assert slow < 2
