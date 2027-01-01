"""The core claim, from end to end: only a person declines, and another one looks again.

`uv run pytest -m oversight` runs this file and every other test that proves a part of it.
"""

from itertools import product
from uuid import uuid4

import pytest
from api_helpers import (
    ACCOUNTS,
    ANNA,
    BORDERLINE,
    HIGH_RISK,
    REASON,
    Apply,
    Customer,
    Officer,
    assert_problem,
    bearer,
    reload,
    staff_token,
    submit,
)
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from glassbox.api.permissions import PERMISSIONS
from glassbox.domain import CaseState, Lane, Role

pytestmark = pytest.mark.oversight


@pytest.fixture(autouse=True)
def _database_exists(engine: Engine) -> None:
    """Create the tables for every test here."""


def test_the_whole_path_of_a_case(
    client: TestClient, engine: Engine, apply: Apply, anna: Officer, ben: Officer
) -> None:
    # Applying gives no decision, and no explanation either.
    case = apply(BORDERLINE)
    customer = Customer(client, case)
    assert customer.status()["status"] == "in_review"
    assert_problem(customer.explanation(), 409, "decision_not_final")

    # The officer gives a view before the page shows the risk, and then declines.
    assert anna.open(case.id)["assessment"] is None
    assert_problem(anna.decide(case.id, "decline"), 409, "preliminary_needed")
    assert anna.think(case.id, "decline").status_code == 201
    assert anna.open(case.id)["assessment"] is not None
    assert anna.decide(case.id, "decline", category="requested_limit").status_code == 200

    # The applicant reads why, and asks for a second look.
    assert customer.status()["status"] == "not_approved"
    why = customer.explanation().json()
    assert why["decided_because"] == "requested_limit"  # The model itself had no objection.
    assert customer.contest("I will pay in smaller steps.").status_code == 201

    # Not the first officer, but another one decides, again with a view of their own first.
    assert anna.queue() == []
    assert_problem(anna.get(f"/v1/reviews/{case.id}"), 409, "second_officer_needed")
    assert ben.think(case.id, "approve").status_code == 201
    assert ben.decide(case.id, "approve").status_code == 200
    assert customer.status()["status"] == "approved"

    # An auditor sees every step, and the computation gives the same result again.
    auditor = bearer(staff_token(engine, Role.AUDITOR))
    record = client.get(f"/v1/audit/decisions/{case.id}", headers=auditor)
    assert record.status_code == 200
    replayed = client.post(f"/v1/audit/decisions/{case.id}/replay", headers=auditor).json()
    assert replayed["differences"] == []
    assert client.get("/v1/audit/verify", headers=auditor).json()["passed"] is True


def test_no_application_is_answered_with_a_decline(client: TestClient, engine: Engine) -> None:
    for account, limit in product(ACCOUNTS, (10_000, 60_000, 900_000)):
        answer = submit(client, {"account_id": account, "requested_limit": limit})
        assert answer.json()["status"] in {"approved", "in_review"}

    with engine.connect() as connection:
        found = connection.execute(text("SELECT DISTINCT lane, state FROM decisions"))
        pairs = {(Lane(lane), CaseState(state)) for lane, state in found}
    assert pairs == {
        (Lane.AUTO_APPROVE, CaseState.FINAL_APPROVED),
        (Lane.BORDERLINE, CaseState.IN_REVIEW),
        (Lane.DECLINE_PROPOSED, CaseState.IN_REVIEW),
    }


WRITING = sorted(path for method, path in PERMISSIONS if method != "GET")


@pytest.mark.parametrize("role", [None, Role.APPLICANT, Role.AUDITOR, Role.ADMIN])
def test_nobody_but_an_officer_moves_a_case(
    client: TestClient, engine: Engine, apply: Apply, role: Role | None
) -> None:
    """Send a decline to every address that changes something."""
    case = apply(HIGH_RISK)
    headers = {"Idempotency-Key": str(uuid4())}
    if role is Role.APPLICANT:
        headers |= Customer(client, case).headers
    elif role is not None:
        headers |= bearer(staff_token(engine, role))
    body = {"verdict": "decline", "category": "credit_use", "rationale": REASON}
    body |= {"opened": Officer(client, engine).open(case.id)["opened"], "statement": ""}

    for path in WRITING:
        url = path.format(decision_id=case.id, username=ANNA)
        status = client.post(url, headers=headers, json=body).status_code
        if url.startswith("/v1/reviews"):
            assert status == (401 if role is None else 403)

    assert reload(engine, case.reference) == case


def test_a_decline_names_the_officer_everywhere(
    engine: Engine, client: TestClient, apply: Apply, anna: Officer
) -> None:
    case = apply(HIGH_RISK)
    assert anna.decide(case.id, "decline").status_code == 200

    query = text(
        "SELECT d.reviewer_id, r.officer FROM decisions d JOIN review_actions r"
        " ON r.decision_id = d.id AND r.kind = 'decision'"
    )
    with engine.connect() as connection:
        assert tuple(connection.execute(query).one()) == (ANNA, ANNA)
