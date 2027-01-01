"""`/v1/reviews`: what an officer sees and when, and how a case is decided."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_helpers import (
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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from glassbox.api import reviews
from glassbox.audit import verify
from glassbox.domain import ActionKind, CaseState, Decision, Lane, Role, Stage, Verdict
from glassbox.store import SqlAuditLog, get_decision, get_review_actions

BORDERLINE: dict[str, object] = LOW_RISK | {"requested_limit": 300_000}  # A large raise
ANNA, BEN = "anna.berg", "ben.roth"
REASON = "The bills of the last months were paid in full and on time."


@pytest.fixture(autouse=True)
def _database_exists(engine: Engine) -> None:
    """Create the tables for every test here."""


class Officer:
    """Somebody who works through the API."""

    def __init__(self, client: TestClient, engine: Engine, name: str = ANNA) -> None:
        self._client = client
        self._headers = bearer(staff_token(engine, Role.OFFICER, name))

    def queue(self, query: str = "") -> list[dict[str, Any]]:
        answer = self._client.get(f"/v1/reviews{query}", headers=self._headers)
        assert answer.status_code == 200
        cases: list[dict[str, Any]] = answer.json()
        return cases

    def get(self, path: str) -> Response:
        return self._client.get(path, headers=self._headers)

    def open(self, case: UUID) -> dict[str, Any]:
        answer = self.get(f"/v1/reviews/{case}")
        assert answer.status_code == 200, answer.text
        view: dict[str, Any] = answer.json()
        return view

    def think(self, case: UUID, verdict: str, opened: str | None = None) -> Response:
        body = {"verdict": verdict, "opened": opened or self.open(case)["opened"]}
        url = f"/v1/reviews/{case}/preliminary"
        return self._client.post(url, headers=self._headers, json=body)

    def decide(self, case: UUID, verdict: str, **changes: object) -> Response:
        body: dict[str, object] = {"verdict": verdict, "category": "repayment_history"}
        opened = changes.pop("opened", None) or self.open(case)["opened"]
        body |= {"rationale": REASON, "opened": opened} | changes
        url = f"/v1/reviews/{case}/decision"
        return self._client.post(url, headers=self._headers, json=body)


@pytest.fixture
def anna(client: TestClient, engine: Engine) -> Officer:
    return Officer(client, engine)


@pytest.fixture
def ben(client: TestClient, engine: Engine) -> Officer:
    return Officer(client, engine, BEN)


Apply = Callable[[dict[str, object]], Decision]


@pytest.fixture
def apply(client: TestClient, engine: Engine) -> Apply:
    def send(body: dict[str, object]) -> Decision:
        answer = submit(client, body)
        assert answer.status_code == 201
        return reload(engine, answer.json()["reference"])

    return send


def reload(engine: Engine, reference: str) -> Decision:
    with Session(engine) as session:
        decision = get_decision(session, reference)
    assert decision is not None
    return decision


def event_types(engine: Engine, case: UUID) -> list[str]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT type FROM audit_events WHERE decision_id = :id ORDER BY sequence"),
            {"id": case.hex},
        )
        return [row.type for row in rows]


def test_the_queue_shows_what_waits_and_the_oldest_first(anna: Officer, apply: Apply) -> None:
    apply(LOW_RISK)  # Approved by the system
    first, second = apply(BORDERLINE), apply(HIGH_RISK)

    queue = anna.queue()

    assert [case["decision_id"] for case in queue] == [str(first.id), str(second.id)]
    assert queue[0]["flags"] == ["large_raise"]
    # Nothing here tells how high the risk is.
    fields = {"decision_id", "reference", "stage", "lane", "flags", "waiting_since"}
    assert set(queue[0]) == fields


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("?lane=borderline", 1),
        ("?lane=decline_proposed", 1),
        ("?flag=large_raise", 1),
        ("?flag=data_quality", 0),
        ("?stage=first", 2),
        ("?stage=contest", 0),
        ("?lane=borderline&flag=large_raise&stage=first", 1),
    ],
)
def test_the_queue_can_be_filtered(anna: Officer, apply: Apply, query: str, found: int) -> None:
    apply(BORDERLINE)
    apply(HIGH_RISK)

    assert len(anna.queue(query)) == found


def test_an_unknown_filter_is_refused(anna: Officer) -> None:
    assert_problem(anna.get("/v1/reviews?lane=risky"), 422, "invalid_request")


def test_no_endpoint_shows_the_score_before_the_officer_has_given_a_view(
    anna: Officer, apply: Apply
) -> None:
    case = apply(BORDERLINE)
    probability = str(case.score.probability)

    view = anna.open(case.id)
    explanation = anna.get(f"/v1/decisions/{case.id}/explanation")
    queue = anna.get("/v1/reviews")
    early = anna.decide(case.id, "approve")

    assert view["preliminary_needed"] is True
    assert (view["probability"], view["assessment"], view["results"]) == (None, None, [])
    assert view["application"]["requested_limit"] == 300_000
    assert_problem(explanation, 409, "preliminary_needed")
    assert_problem(early, 409, "preliminary_needed")
    for answer in (explanation, queue, early, anna.get(f"/v1/reviews/{case.id}")):
        assert probability not in answer.text
        assert "log_odds" not in answer.text
        assert "threshold" not in answer.text


def test_the_score_follows_after_the_view(anna: Officer, ben: Officer, apply: Apply) -> None:
    case = apply(BORDERLINE)

    answer = anna.think(case.id, "decline")

    assert answer.status_code == 201
    assert answer.json()["preliminary"] == "decline"
    assert answer.json()["probability"] == case.score.probability
    assert answer.json()["assessment"]["contributions"]
    assert anna.get(f"/v1/decisions/{case.id}/explanation").status_code == 200
    # A colleague still has to think first.
    assert ben.open(case.id)["preliminary_needed"] is True


def test_the_view_cannot_be_changed(anna: Officer, apply: Apply, engine: Engine) -> None:
    case = apply(BORDERLINE)
    assert anna.think(case.id, "decline").status_code == 201

    assert_problem(anna.think(case.id, "approve"), 409, "preliminary_recorded")

    with Session(engine) as session:
        actions = get_review_actions(session, case.id)
    assert [action.verdict for action in actions] == [Verdict.DECLINE]


def test_a_proposed_decline_needs_no_view(anna: Officer, apply: Apply) -> None:
    case = apply(HIGH_RISK)

    view = anna.open(case.id)

    assert view["lane"] == Lane.DECLINE_PROPOSED
    assert view["preliminary_needed"] is False
    assert view["probability"] == case.score.probability
    assert_problem(anna.think(case.id, "approve"), 409, "preliminary_not_needed")


@pytest.mark.parametrize(
    ("verdict", "state"),
    [("approve", CaseState.FINAL_APPROVED), ("decline", CaseState.FINAL_DECLINED)],
)
def test_an_officer_decides(
    anna: Officer, apply: Apply, engine: Engine, verdict: str, state: CaseState
) -> None:
    """Approving a proposed decline goes against the model, and is just as easy."""
    case = apply(HIGH_RISK)

    answer = anna.decide(case.id, verdict)

    assert answer.status_code == 200
    assert (answer.json()["verdict"], answer.json()["decided_by"]) == (verdict, ANNA)
    after = reload(engine, case.reference)
    assert (after.state, after.reviewer_id) == (state, ANNA)
    assert anna.queue() == []
    assert event_types(engine, case.id)[-2:] == ["state_changed", "review_decision"]
    with Session(engine) as session:
        (action,) = get_review_actions(session, case.id)
        assert verify(SqlAuditLog(session), SecretStr(AUDIT_KEY)).broken is None
    assert (action.stage, action.kind) == (Stage.FIRST, ActionKind.DECISION)
    assert action.rationale == REASON
    assert 0 <= action.seconds < 60


@pytest.mark.parametrize(
    "changes",
    [
        {"category": None},
        {"category": "bad_feeling"},
        {"rationale": None},
        {"rationale": "too short"},
        {"rationale": " " * 50},
        {"rationale": "x" * 2_001},
        {"verdict": "maybe"},
        {"opened": "invented"},
        {"extra": 1},
    ],
)
def test_a_decision_without_a_justification_is_refused(
    anna: Officer, apply: Apply, engine: Engine, changes: dict[str, object]
) -> None:
    case = apply(HIGH_RISK)

    answer = anna.decide(case.id, **({"verdict": "decline"} | changes))  # type: ignore[arg-type]

    assert_problem(answer, 422, "invalid_request")
    assert reload(engine, case.reference).state is CaseState.IN_REVIEW


def test_the_time_belongs_to_one_case_and_one_officer(
    anna: Officer, ben: Officer, apply: Apply
) -> None:
    case, other = apply(HIGH_RISK), apply(HIGH_RISK)

    for opened in (ben.open(case.id)["opened"], anna.open(other.id)["opened"]):
        answer = anna.decide(case.id, "approve", opened=opened)
        problem = assert_problem(answer, 422, "invalid_request")
        assert problem["errors"][0]["code"] == "case_not_opened"


def test_the_faster_colleague_wins(anna: Officer, ben: Officer, apply: Apply) -> None:
    case = apply(HIGH_RISK)
    opened = ben.open(case.id)["opened"]
    assert anna.decide(case.id, "approve").status_code == 200

    problem = assert_problem(ben.decide(case.id, "decline", opened=opened), 409, "case_decided")

    assert problem["result"]["decided_by"] == ANNA
    assert problem["result"]["verdict"] == "approve"
    assert problem["result"]["decided_at"]
    assert ben.open(case.id)["results"][0]["decided_by"] == ANNA


def test_two_decisions_at_the_same_moment(
    anna: Officer, ben: Officer, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    work = [(anna, "approve", anna.open(case.id)), (ben, "decline", ben.open(case.id))]

    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda w: w[0].decide(case.id, w[1], opened=w[2]["opened"]), work))

    assert sorted(answer.status_code for answer in answers) == [200, 409]
    with Session(engine) as session:
        assert len(get_review_actions(session, case.id)) == 1
        assert verify(SqlAuditLog(session), SecretStr(AUDIT_KEY)).broken is None


def test_nothing_is_decided_when_the_audit_log_cannot_be_written(
    anna: Officer, apply: Apply, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = apply(HIGH_RISK)

    def fail(*_: object, **__: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(reviews, "append", fail)
    answer = anna.decide(case.id, "decline")

    assert answer.status_code == 500
    assert reload(engine, case.reference).state is CaseState.IN_REVIEW
    with Session(engine) as session:
        assert get_review_actions(session, case.id) == []


def test_other_cases_cannot_be_opened(anna: Officer, apply: Apply) -> None:
    automatic = apply(LOW_RISK)

    for case in (automatic.id, uuid4()):
        assert_problem(anna.get(f"/v1/reviews/{case}"), 404, "case_not_found")


def test_a_case_opens_without_its_details_once_they_are_erased(
    anna: Officer, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM explanations"))
        connection.execute(text("DELETE FROM applications"))

    view = anna.open(case.id)

    assert (view["application"], view["history"], view["assessment"]) == (None, None, None)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE review_actions SET verdict = 'approve'",
        "DELETE FROM review_actions",
        "INSERT OR REPLACE INTO review_actions SELECT * FROM review_actions",
        # A second decision, by somebody else
        "INSERT INTO review_actions (decision_id, stage, kind, officer, verdict, category,"
        " rationale, seconds, created_at) SELECT decision_id, stage, kind, 'other', verdict,"
        " category, rationale, seconds, created_at FROM review_actions",
        # A decision without a reason
        "INSERT INTO review_actions (decision_id, stage, kind, officer, verdict, seconds,"
        " created_at) SELECT decision_id, 'contest', kind, 'other', verdict, seconds, created_at"
        " FROM review_actions",
    ],
)
def test_the_database_keeps_what_people_decided(
    anna: Officer, apply: Apply, engine: Engine, statement: str
) -> None:
    assert anna.decide(apply(HIGH_RISK).id, "decline").status_code == 200

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(statement))
