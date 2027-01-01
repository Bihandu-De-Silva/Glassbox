"""The pages of the staff in front of the real service, without a browser."""

import httpx2
import pytest
from api_helpers import ANNA, BEN, BORDERLINE, HIGH_RISK, REASON, ROOT, Apply, Officer, reload
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from staff_page import (
    DE,
    EN,
    PASSWORD,
    SignIn,
    click,
    connect,
    enter,
    open_staff_page,
    shown,
)
from streamlit.testing.v1 import AppTest

from glassbox.domain import CaseState, Decision, Role


def fill_in(page: AppTest, verdict: str, category: str = "credit_use") -> None:
    page.radio(key="staff_verdict").set_value(verdict)
    page.selectbox(key="staff_category").set_value(category)
    page.text_area(key="staff_rationale").set_value(REASON)


def test_a_borderline_case_from_the_queue_to_the_decision(
    sign_in: SignIn, apply: Apply, engine: Engine
) -> None:
    case = apply(BORDERLINE)
    page = sign_in(ANNA)
    assert case.reference in shown(page)
    assert EN["queue.flag.large_raise"] in shown(page)

    click(page, f"open_{case.id}")

    # The facts, and nothing about what the model thinks, also not in what the page remembers
    assert EN["preliminary.heading"] in shown(page)
    assert "300,000" in shown(page)
    assert EN["assessment.heading"] not in shown(page)
    assert not [box for box in page.radio if box.key == "staff_verdict"]
    assert str(case.score.probability) not in str(page.session_state["staff_case"])
    assert page.radio(key="staff_view").value is None
    click(page, "send_view")
    assert EN["preliminary.missing"] in shown(page)

    page.radio(key="staff_view").set_value("decline")
    click(page, "send_view")

    said = shown(page)
    assert EN["assessment.your_view"].format(view=EN["verdict.decline"]) in said
    assert f"**{case.score.probability:.0%}**" in said
    assert EN["features.months_late"] in said
    assert EN["preliminary.heading"] not in said
    # Nothing is chosen beforehand, not even the officer's own view.
    assert page.radio(key="staff_verdict").value is None
    assert page.selectbox(key="staff_category").value is None
    click(page, "decide")
    assert EN["case.incomplete"] in shown(page)

    fill_in(page, "approve")
    click(page, "decide")

    assert EN["case.saved.approve"] in shown(page)
    assert EN["queue.empty"] in shown(page)
    assert reload(engine, case.reference).state is CaseState.FINAL_APPROVED


@pytest.mark.parametrize(
    ("verdict", "state"),
    [("approve", CaseState.FINAL_APPROVED), ("decline", CaseState.FINAL_DECLINED)],
)
def test_going_against_the_proposal_takes_no_more_steps(
    sign_in: SignIn, apply: Apply, engine: Engine, verdict: str, state: CaseState
) -> None:
    case = apply(HIGH_RISK)
    page = sign_in(ANNA)

    click(page, f"open_{case.id}")
    assert EN["assessment.lane.decline_proposed"] in shown(page)
    fill_in(page, verdict)
    click(page, "decide")

    assert EN[f"case.saved.{verdict}"] in shown(page)
    assert reload(engine, case.reference).state is state


def test_a_case_that_a_colleague_has_decided_shows_the_result(
    sign_in: SignIn, apply: Apply, ben: Officer
) -> None:
    case = apply(HIGH_RISK)
    page = sign_in(ANNA)
    click(page, f"open_{case.id}")
    assert ben.decide(case.id, "approve").status_code == 200

    fill_in(page, "decline")
    click(page, "decide")

    said = shown(page)
    assert EN["staff.problems.case_decided"] in said
    assert f"**Approved** by {BEN}, " in said
    assert " UTC" in said  # The test has no clock of a reader.
    assert REASON in said
    assert EN["queue.empty"] in said

    # The next case starts empty.
    other = apply(HIGH_RISK)
    click(page, "refresh")
    click(page, f"open_{other.id}")
    assert page.radio(key="staff_verdict").value is None
    assert page.text_area(key="staff_rationale").value == ""


def contest(engine: Engine, case: Decision, statement: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO contests (decision_id, statement, state, first_officer, created_at)"
                " SELECT id, :statement, 'waiting', reviewer_id, created_at FROM decisions"
            ),
            {"statement": statement},
        )
        connection.execute(text("UPDATE decisions SET state = 'contested'"))


@pytest.mark.parametrize("statement", ["<script>alert(1)</script> **I was ill.**", ""])
def test_a_contested_case_shows_the_statement_as_text(
    sign_in: SignIn, apply: Apply, anna: Officer, engine: Engine, statement: str
) -> None:
    case = apply(HIGH_RISK)
    assert anna.decide(case.id, "decline").status_code == 200
    contest(engine, case, statement)

    assert EN["queue.empty"] in shown(sign_in(ANNA))
    page = sign_in(BEN)
    assert EN["queue.stage.contest"] in shown(page)
    click(page, f"open_{case.id}")

    if statement:
        assert statement in [element.value for element in page.text]  # Not Markdown, not HTML
    else:
        assert EN["case.no_statement"] in shown(page)
    assert f"**Declined** by {ANNA}, " in shown(page)
    fill_in(page, "approve")
    click(page, "decide")
    assert EN["case.saved.approve"] in shown(page)


def test_the_filters_and_an_empty_queue(sign_in: SignIn, apply: Apply) -> None:
    page = sign_in(ANNA)
    assert EN["queue.empty"] in shown(page)

    case = apply(HIGH_RISK)
    page.selectbox(key="staff_filter_lane").set_value("borderline").run()
    assert EN["queue.none_found"] in shown(page)
    page.selectbox(key="staff_filter_lane").set_value("decline_proposed").run()
    assert case.reference in shown(page)


def test_the_language_switch_translates_the_reasons_and_keeps_the_answers(
    sign_in: SignIn, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    page = sign_in(ANNA)
    click(page, f"open_{case.id}")
    fill_in(page, "decline")
    opened = page.session_state["staff_case"].opened

    page.segmented_control(key="language").set_value("de").run()

    assert not page.exception
    said = shown(page)
    assert DE["assessment.reasons"] in said
    reasons = page.session_state["staff_case"].assessment.reasons
    assert any("Kreditrahmen" in reason.text or "Zahlung" in reason.text for reason in reasons)
    assert "48.000" in said
    assert page.session_state["staff_case"].opened == opened  # The time goes on.
    assert page.radio(key="staff_verdict").value == "decline"
    assert page.text_area(key="staff_rationale").value == REASON
    click(page, "decide")
    assert DE["case.saved.decline"] in shown(page)


def test_a_wrong_password_and_an_expired_sign_in(
    client: TestClient, sign_in: SignIn, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    page = sign_in(ANNA)
    click(page, "sign_out")
    assert "staff" not in page.session_state
    enter(page, ANNA, "wrong-password")
    assert EN["staff.problems.sign_in_failed"] in shown(page)
    assert case.reference not in shown(page)

    enter(page, ANNA, PASSWORD)
    click(page, f"open_{case.id}")
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET disabled = 1"))
    fill_in(page, "decline")
    click(page, "decide")

    assert EN["staff.problems.not_signed_in"] in shown(page)
    assert case.reference not in shown(page)
    assert "staff_case" not in page.session_state


def test_a_service_that_is_down_is_explained_and_the_answers_stay(
    client: TestClient, sign_in: SignIn, apply: Apply, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("planned")

    case = apply(HIGH_RISK)
    page = sign_in(ANNA)
    click(page, f"open_{case.id}")
    fill_in(page, "decline")
    down = httpx2.Client(base_url="http://x", transport=httpx2.MockTransport(refuse))
    connect(monkeypatch, down)
    click(page, "decide")

    assert EN["staff.problems.unavailable"] in shown(page)
    assert page.text_area(key="staff_rationale").value == REASON

    connect(monkeypatch, client)
    click(page, "decide")
    assert EN["case.saved.decline"] in shown(page)


def test_an_administrator_sees_no_cases(sign_in: SignIn, apply: Apply) -> None:
    case = apply(HIGH_RISK)
    page = sign_in(Role.ADMIN)

    assert EN["staff.no_pages"] in shown(page)
    assert case.reference not in shown(page)


def test_the_start_page_belongs_to_the_applicants(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    connect(monkeypatch, client)
    page = AppTest.from_file(str(ROOT / "src/glassbox/ui/app.py"), default_timeout=30).run()

    assert EN["page.title"] in [title.value for title in page.title]
    assert open_staff_page().title[0].value == EN["staff.title"]
