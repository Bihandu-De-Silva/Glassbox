"""The pages for auditors in front of the real service, without a browser."""

import json
from pathlib import Path

import pytest
from api_helpers import ANNA, BEN, BORDERLINE, HIGH_RISK, LOW_RISK, REASON, Apply, Officer
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from staff_page import DE, EN, SignIn, click, shown
from streamlit.testing.v1 import AppTest

from glassbox.domain import Role
from glassbox.ui.text import NOTHING


def go_to(page: AppTest, section: str) -> None:
    page.segmented_control(key="staff_section").set_value(section).run()
    assert not page.exception, page.exception


def widgets(page: AppTest) -> set[str]:
    boxes = [*page.text_input, *page.text_area, *page.selectbox, *page.radio, *page.checkbox]
    return {str(box.key) for box in [*boxes, *page.number_input, *page.multiselect]}


def test_an_auditor_reads_the_timeline_and_replays(
    sign_in: SignIn, apply: Apply, anna: Officer
) -> None:
    apply(LOW_RISK)
    case = apply(BORDERLINE)
    assert anna.think(case.id, "decline").status_code == 201
    assert anna.decide(case.id, "approve").status_code == 200
    page = sign_in(Role.AUDITOR)
    assert EN["audit.latest"] in shown(page)

    page.text_input(key="staff_reference").set_value(f" {case.reference.lower()} ").run()
    assert len([button for button in page.button if str(button.key).startswith("open_")]) == 1
    click(page, f"open_{case.id}")

    said = shown(page)
    events = ["decision_recorded", "review_preliminary", "review_decision", "state_changed"]
    assert all(EN[f"audit.event.{event}"] in said for event in events)
    assert f"{ANNA}: **{EN['verdict.decline']}**" in said
    assert f"{ANNA}: **{EN['verdict.approve']}**" in said
    assert REASON in said
    assert case.score.bundle_id in said
    assert "300,000" in said
    assert not widgets(page)  # Nothing to edit

    click(page, "replay")
    assert EN["audit.match"] in shown(page)
    assert EN["audit.event.decision_replayed"] in shown(page)

    page.segmented_control(key="language").set_value("de").run()
    assert not page.exception
    assert DE["audit.match"] in shown(page)
    assert DE["audit.event.decision_replayed"] in shown(page)


def test_a_mismatch_shows_each_difference(sign_in: SignIn, apply: Apply, engine: Engine) -> None:
    case = apply(HIGH_RISK)
    with engine.begin() as connection:
        connection.execute(text("UPDATE decisions SET probability = 0.5"))
    page = sign_in(Role.AUDITOR)
    click(page, f"open_{case.id}")
    click(page, "replay")

    assert EN["audit.mismatch"] in shown(page)
    table = page.table[0].value
    assert table[EN["audit.what"]].tolist() == [
        EN["audit.aspect.stored_record"],
        EN["audit.aspect.probability"],
    ]
    assert table[EN["audit.recorded"]].tolist() == [NOTHING, "0.500000"]
    assert EN["audit.match"] not in shown(page)


def test_what_cannot_be_replayed_is_not_called_a_mismatch(
    sign_in: SignIn, apply: Apply, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM explanations"))
        connection.execute(text("DELETE FROM applications"))
    page = sign_in(Role.AUDITOR)
    click(page, f"open_{case.id}")
    click(page, "replay")

    said = shown(page)
    assert EN["audit.not_possible"] in said
    assert EN["audit.obstacle.erased"] in said
    assert EN["audit.mismatch"] not in said


def test_a_contested_case_shows_the_statement_as_text(
    sign_in: SignIn, apply: Apply, anna: Officer, ben: Officer, engine: Engine
) -> None:
    case = apply(HIGH_RISK)
    assert anna.decide(case.id, "decline").status_code == 200
    statement = "<script>alert(1)</script> **I was ill.**"
    contest(engine, statement)
    assert ben.decide(case.id, "decline").status_code == 200

    page = sign_in(Role.AUDITOR)
    click(page, f"open_{case.id}")

    assert statement in [element.value for element in page.text]
    assert EN["audit.state.final_upheld"] in shown(page)
    assert f"{BEN}: **{EN['verdict.decline']}**" in shown(page)


def contest(engine: Engine, statement: str) -> None:
    """Contest the only decision, with an entry in the log that the page can show."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO contests (decision_id, statement, state, first_officer, created_at)"
                " SELECT id, :statement, 'waiting', reviewer_id, created_at FROM decisions"
            ),
            {"statement": statement},
        )
        connection.execute(text("UPDATE decisions SET state = 'contested'"))
        connection.execute(
            text(
                "INSERT INTO audit_events SELECT max(sequence) + 1, 'contest_recorded',"
                " decision_id, payload_hmac, previous_hash, hash, occurred_at FROM audit_events"
            )
        )


def test_the_check_of_the_log_passes_or_names_the_broken_entry(
    sign_in: SignIn, apply: Apply, engine: Engine
) -> None:
    apply(HIGH_RISK)
    page = sign_in(Role.AUDITOR)
    go_to(page, "log")
    assert EN["log.passed"].split("{")[0] not in shown(page)

    click(page, "check_log")
    assert EN["log.passed"].split("{")[0] in shown(page)
    assert len(page.code[0].value.split(":")[1]) == 64

    with engine.begin() as connection:
        connection.execute(text("DROP TRIGGER audit_events_no_update"))
        connection.execute(text("UPDATE audit_events SET type = 'other' WHERE sequence = 3"))
    click(page, "check_log")
    assert EN["log.broken"].format(number=3, count=2) in shown(page)
    assert "it was changed" in shown(page)
    assert EN["log.what_now"] in shown(page)


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_model_page_shows_what_the_bundle_says(
    client: TestClient, sign_in: SignIn, bundle: Path, language: str
) -> None:
    page = sign_in(Role.AUDITOR)
    page.segmented_control(key="language").set_value(language).run()
    go_to(page, "model")
    words = {"en": EN, "de": DE}[language]
    fairness = json.loads((bundle / "fairness.json").read_text())
    groups = [group for one in fairness["measurement"]["comparisons"] for group in one["groups"]]
    small = [group["name"] for group in groups if group["metrics"] is None]

    said = shown(page)
    assert words["model.invented"] in said
    offline = words["model.offline"].split("{rows}")[1]
    assert offline in said
    # Every group is there, and one that is too small says so.
    assert small
    tables = [table.value for table in page.table if words["model.customers"] in table.value]
    listed = {
        row[words["model.group"]]: row[words["model.metric.approval_rate"]]
        for table in tables
        if words["model.group"] in table
        for _, row in table.iterrows()
    }
    assert set(listed) == {words[f"groups.{group['name']}"] for group in groups}
    for name in small:
        assert listed[words[f"groups.{name}"]] == words["model.suppressed"]
    # Four charts, each after a sentence and with a table
    assert len(page.get("vega_lite_chart")) == 4
    assert "score for fairness" not in said.replace(words["model.fairness_intro"], "")
    assert not widgets(page)


def test_officers_do_not_see_these_pages(sign_in: SignIn) -> None:
    page = sign_in(ANNA)

    assert EN["audit.decisions"] not in [header.value for header in page.header]
    assert not [box for box in page.segmented_control if box.key == "staff_section"]
