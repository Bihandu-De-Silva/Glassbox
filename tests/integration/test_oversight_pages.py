"""Figures about the human reviews, through the API and on the pages."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from api_helpers import ANNA, BEN, HIGH_RISK, Apply, Officer, bearer, staff_token
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from staff_page import EN, SignIn, shown

from glassbox.domain import (
    ActionKind,
    CaseState,
    Category,
    Decision,
    Lane,
    ReviewAction,
    Role,
    Score,
    Stage,
    Verdict,
)
from glassbox.store import add_decision, add_review_action

JANUARY = datetime(2027, 1, 10, 12, tzinfo=UTC)


def add_reviews(
    engine: Engine, officer: str, verdicts: Sequence[Verdict], start: datetime = JANUARY
) -> None:
    """Store decided cases directly. Sending them all through the API would take minutes."""
    with Session(engine) as session, session.begin():
        for number, verdict in enumerate(verdicts):
            declined = verdict is Verdict.DECLINE
            decision = Decision(
                id=uuid4(),
                reference=f"GBX-{uuid4().hex[:4].upper()}-{uuid4().hex[:4].upper()}",
                score=Score(probability=0.4, bundle_id="b"),
                lane=Lane.DECLINE_PROPOSED,
                state=CaseState.FINAL_DECLINED if declined else CaseState.FINAL_APPROVED,
                policy_version="1",
                reviewer_id=officer,
                created_at=start,
            )
            add_decision(session, decision)
            action = ReviewAction(
                decision_id=decision.id,
                stage=Stage.FIRST,
                kind=ActionKind.DECISION,
                officer=officer,
                verdict=verdict,
                category=Category.CREDIT_USE,
                rationale="Written by a test.",
                seconds=30,
                created_at=start + timedelta(minutes=number),
            )
            add_review_action(session, action)


def number_of_warnings(engine: Engine) -> int:
    with engine.connect() as connection:
        query = text("SELECT count(*) FROM audit_events WHERE type = 'oversight_warning'")
        return int(connection.execute(query).scalar_one())


CONFIRM, OVERRIDE = Verdict.DECLINE, Verdict.APPROVE


def test_the_fiftieth_confirmation_is_recorded_once_and_blocks_nothing(
    anna: Officer, ben: Officer, apply: Apply, engine: Engine
) -> None:
    add_reviews(engine, ANNA, [CONFIRM] * 48)
    cases = [apply(HIGH_RISK) for _ in range(5)]

    seen = []
    for case, verdict in zip(cases, ["decline"] * 3 + ["approve", "decline"], strict=True):
        assert anna.decide(case.id, verdict).status_code == 200
        own = anna.get("/v1/oversight/mine").json()
        seen.append((own["confirmed_in_a_row"], number_of_warnings(engine)))

    assert seen == [(49, 0), (50, 1), (51, 1), (0, 1), (1, 1)]
    assert ben.get("/v1/oversight/mine").json()["confirmed_in_a_row"] == 0


def test_officers_see_only_themselves(
    client: TestClient, anna: Officer, ben: Officer, engine: Engine
) -> None:
    add_reviews(engine, ANNA, [CONFIRM] * 200)
    add_reviews(engine, BEN, [OVERRIDE] * 3)

    assert ben.get("/v1/oversight").status_code == 403
    mine = ben.get("/v1/oversight/mine")
    assert mine.json()["figures"]["cases"] == 3
    assert ANNA not in mine.text
    assert "officer" not in anna.get("/v1/oversight/mine").json()


def test_auditors_see_figures_per_lane_month_and_invented_group(
    client: TestClient, engine: Engine
) -> None:
    add_reviews(engine, ANNA, [OVERRIDE] * 50 + [CONFIRM] * 150)
    add_reviews(engine, BEN, [OVERRIDE] * 20, start=JANUARY + timedelta(days=31))

    headers = bearer(staff_token(engine, Role.AUDITOR))
    found = client.get("/v1/oversight", headers=headers).json()

    assert found["total"]["cases"] == 220
    assert found["total"]["override_rate"] == pytest.approx(70 / 220)
    assert [entry["lane"] for entry in found["by_lane"]] == ["decline_proposed"]
    months = {entry["month"]: entry["figures"]["override_rate"] for entry in found["by_month"]}
    assert months == {"2027-01": 0.25, "2027-02": None}
    assert sum(entry["figures"]["cases"] for entry in found["by_group"]) == 220
    assert found["long_rows"] == [{"officer": ANNA, "confirmed": 150}]


def test_the_pages_show_the_warning_and_say_that_groups_are_invented(
    sign_in: SignIn, engine: Engine
) -> None:
    add_reviews(engine, ANNA, [OVERRIDE] * 160 + [CONFIRM] * 50)

    officer = sign_in(ANNA)
    assert EN["oversight.own_row"].format(count=50) in shown(officer)
    assert EN["queue.empty"] in shown(officer)  # Work goes on.
    assert EN["oversight.own_row"].split("{")[0] not in shown(sign_in(BEN))

    auditor = sign_in(Role.AUDITOR)
    auditor.segmented_control(key="staff_section").set_value("oversight").run()
    assert not auditor.exception
    said = shown(auditor)
    assert EN["oversight.long_row"].format(name=ANNA, count=50) in said
    assert EN["oversight.definition"] in said
    assert EN["oversight.invented"] in said
    assert "76.2%" in said
    assert "too few" in said


def test_real_operation_shows_no_groups(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = client.app.state  # type: ignore[attr-defined]
    monkeypatch.setattr(state, "service", replace(state.service, demo=False))
    headers = bearer(staff_token(engine, Role.AUDITOR))

    assert client.get("/v1/oversight", headers=headers).json()["by_group"] is None
