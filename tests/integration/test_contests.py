"""Contesting a decline: once, without a reason, and decided by somebody else."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from api_helpers import (
    ANNA,
    AUDIT_KEY,
    BEN,
    BORDERLINE,
    HIGH_RISK,
    LOW_RISK,
    Apply,
    Officer,
    assert_problem,
    bearer,
    reload,
)
from fastapi.testclient import TestClient
from httpx2 import Response
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from glassbox.api.tokens import create_token
from glassbox.audit import verify
from glassbox.domain import CaseState, Decision
from glassbox.store import SqlAuditLog, get_contest, get_review_actions

SCRIPT = "<script>alert('hello')</script> I was in hospital."


@pytest.fixture(autouse=True)
def _database_exists(engine: Engine) -> None:
    """Create the tables for every test here."""


class Customer:
    """The applicant behind one decision."""

    def __init__(self, client: TestClient, decision: Decision) -> None:
        self._client = client
        self._decision = decision
        now = decision.created_at
        self._headers = bearer(create_token(SecretStr(AUDIT_KEY), decision.reference, now))

    def contest(self, statement: object = "", case: UUID | None = None) -> Response:
        url = f"/v1/decisions/{case or self._decision.id}/contest"
        return self._client.post(url, headers=self._headers, json={"statement": statement})

    def status(self) -> dict[str, Any]:
        url = f"/v1/applications/{self._decision.reference}"
        answer: dict[str, Any] = self._client.get(url, headers=self._headers).json()
        return answer

    def explanation(self) -> Response:
        url = f"/v1/decisions/{self._decision.id}/explanation"
        return self._client.get(url, headers=self._headers)


@pytest.fixture
def declined(anna: Officer, apply: Apply) -> Decision:
    case = apply(HIGH_RISK)
    assert anna.decide(case.id, "decline", category="credit_use").status_code == 200
    return case


@pytest.fixture
def customer(client: TestClient, declined: Decision) -> Customer:
    return Customer(client, declined)


@pytest.mark.parametrize(
    ("verdict", "status", "contest"),
    [("approve", "approved", "overturned"), ("decline", "not_approved", "upheld")],
)
def test_a_second_officer_decides_again(
    customer: Customer,
    declined: Decision,
    ben: Officer,
    engine: Engine,
    verdict: str,
    status: str,
    contest: str,
) -> None:
    assert customer.explanation().json()["can_contest"] is True
    assert customer.explanation().json()["decided_because"] == "credit_use"

    answer = customer.contest(SCRIPT)

    assert answer.status_code == 201
    assert answer.json()["state"] == "waiting"
    assert customer.status()["status"] == "in_review"
    (waiting,) = ben.queue("?stage=contest")
    assert waiting["waiting_since"] > waiting_before(engine, declined)
    view = ben.open(declined.id)
    assert view["statement"] == SCRIPT  # As it was written; the page shows it as text.
    assert view["results"][0]["decided_by"] == ANNA

    assert ben.decide(declined.id, verdict, category="repayment_history").status_code == 200

    after = customer.status()
    assert (after["status"], after["contest"]["state"]) == (status, contest)
    assert after["contest"]["decided_at"]
    # The first officer stays the reviewer, and the contest names the second.
    assert reload(engine, declined.reference).reviewer_id == ANNA
    with Session(engine) as session:
        stored = get_contest(session, declined.id)
        actions = get_review_actions(session, declined.id)
        assert verify(SqlAuditLog(session), SecretStr(AUDIT_KEY)).broken is None
    assert stored is not None
    assert (stored.first_officer, stored.second_officer) == (ANNA, BEN)
    assert [(action.stage, action.officer) for action in actions] == [
        ("first", ANNA),
        ("contest", BEN),
    ]
    explanation = customer.explanation().json()
    assert explanation["can_contest"] is False
    assert explanation.get("decided_because") == (
        "repayment_history" if verdict == "decline" else None
    )


def waiting_before(engine: Engine, case: Decision) -> str:
    return reload(engine, case.reference).created_at.isoformat()


def test_the_first_officer_cannot_decide_the_contest(
    customer: Customer, declined: Decision, anna: Officer, ben: Officer, engine: Engine
) -> None:
    assert customer.contest().status_code == 201

    assert anna.queue() == []
    opened = ben.open(declined.id)["opened"]
    for answer in (
        anna.get(f"/v1/reviews/{declined.id}"),
        anna.think(declined.id, "decline", opened=opened),
        anna.decide(declined.id, "decline", opened=opened),
    ):
        assert_problem(answer, 409, "second_officer_needed")
    assert reload(engine, declined.reference).state is CaseState.CONTESTED


def test_a_decision_can_be_contested_once(
    customer: Customer, declined: Decision, ben: Officer
) -> None:
    assert customer.contest().status_code == 201
    assert_problem(customer.contest("Again"), 409, "already_contested")

    assert ben.decide(declined.id, "decline").status_code == 200
    assert_problem(customer.contest("And again"), 409, "already_contested")


def test_only_a_decline_can_be_contested(client: TestClient, apply: Apply, anna: Officer) -> None:
    approved, waiting = apply(LOW_RISK), apply(HIGH_RISK)

    for case in (approved, waiting):
        assert_problem(Customer(client, case).contest(), 409, "not_declined")


def test_nobody_contests_the_decision_of_another(
    client: TestClient, declined: Decision, apply: Apply
) -> None:
    other = Customer(client, apply(LOW_RISK))

    answers = [other.contest(case=case) for case in (declined.id, uuid4())]

    problems = [assert_problem(answer, 404, "decision_not_found") for answer in answers]
    assert problems[0]["detail"] == problems[1]["detail"]


@pytest.mark.parametrize("statement", ["x" * 2_001, None, 5])
def test_a_wrong_statement_is_refused(
    customer: Customer, declined: Decision, engine: Engine, statement: object
) -> None:
    assert_problem(customer.contest(statement), 422, "invalid_request")
    assert reload(engine, declined.reference).state is CaseState.FINAL_DECLINED


def test_the_second_officer_of_a_borderline_case_thinks_first_too(
    client: TestClient, anna: Officer, ben: Officer, apply: Apply
) -> None:
    case = apply(BORDERLINE)
    assert anna.think(case.id, "decline").status_code == 201
    assert anna.decide(case.id, "decline").status_code == 200
    assert Customer(client, case).contest("Please look again.").status_code == 201

    view = ben.open(case.id)

    assert view["preliminary_needed"] is True
    assert view["statement"] == "Please look again."
    # Not even that a colleague had a reason, which could sway them
    assert (view["probability"], view["assessment"], view["results"]) == (None, None, [])
    assert_problem(ben.decide(case.id, "approve"), 409, "preliminary_needed")
    assert ben.think(case.id, "approve").json()["results"][0]["decided_by"] == ANNA
    assert ben.decide(case.id, "approve").status_code == 200


NEW_CONTEST = (
    "INSERT INTO contests (decision_id, statement, state, first_officer, created_at)"
    " SELECT id, '', 'waiting', {officer}, created_at FROM decisions"
)


@pytest.mark.parametrize(
    "statement",
    [
        # Contested without a request
        "UPDATE decisions SET state = 'contested'",
        # Another first officer, so that the real one could decide again
        NEW_CONTEST.format(officer="'somebody.else'"),
    ],
)
def test_the_database_refuses_a_contest_that_is_not_one(
    declined: Decision, engine: Engine, statement: str
) -> None:
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(statement))


def test_the_database_refuses_to_contest_what_is_not_declined(apply: Apply, engine: Engine) -> None:
    apply(HIGH_RISK)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(NEW_CONTEST.format(officer="'anna.berg'")))


CLOSE = "UPDATE contests SET state = 'upheld', decided_at = created_at, second_officer = "


@pytest.mark.parametrize(
    "statements",
    [
        [f"{CLOSE} first_officer"],
        [f"{CLOSE} NULL"],
        # The first officer renamed, so that they look like another person
        ["UPDATE decisions SET reviewer_id = 'somebody.else'"],
        ["UPDATE decisions SET state = 'final_upheld'"],
        ["UPDATE decisions SET state = 'final_approved'"],
        # One says upheld and the other approved
        [f"{CLOSE} 'ben.roth'", "UPDATE decisions SET state = 'final_approved'"],
        ["DELETE FROM contests"],
        [f"{CLOSE} 'ben.roth'", "UPDATE contests SET second_officer = 'carl.vogt'"],
    ],
)
def test_the_database_wants_a_second_officer(
    customer: Customer, engine: Engine, statements: list[str]
) -> None:
    assert customer.contest().status_code == 201

    with engine.begin() as connection:
        for statement in statements[:-1]:
            connection.execute(text(statement))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(statements[-1]))


def test_the_statement_can_be_erased_later(
    customer: Customer, declined: Decision, ben: Officer, engine: Engine
) -> None:
    assert customer.contest(SCRIPT).status_code == 201
    assert ben.decide(declined.id, "approve").status_code == 200

    with engine.begin() as connection:
        connection.execute(text("UPDATE contests SET statement = ''"))

    assert ben.open(declined.id)["statement"] == ""
