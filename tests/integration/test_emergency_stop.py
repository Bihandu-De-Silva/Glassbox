"""One command sends every new case to a person, also when nobody can read the switch."""

from collections.abc import Callable
from pathlib import Path

import pytest
from api_helpers import (
    ANNA,
    AUDIT_KEY,
    HIGH_RISK,
    LOW_RISK,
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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from staff_page import DE, EN, SignIn, shown
from typer.testing import CliRunner

from glassbox.api import applications
from glassbox.api.replay import replay
from glassbox.audit import verify
from glassbox.cli import app
from glassbox.domain import CaseState, Lane, Role, ScoreFlag
from glassbox.store import SqlAuditLog

WHY = "Many approvals look wrong today."
FIXED = "The cause was found and repaired."
KEY = SecretStr(AUDIT_KEY)


def run(*arguments: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, ["ops", *arguments])
    assert result.exit_code == code, result.output
    return result.output


def execute(engine: Engine, *statements: str) -> None:
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def event_types(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        found = connection.execute(text("SELECT type FROM audit_events ORDER BY sequence"))
        return list(found.scalars())


def test_pause_apply_resume_and_apply(engine: Engine, apply: Apply) -> None:
    before = apply(LOW_RISK)
    assert before.lane is Lane.AUTO_APPROVE

    run("pause-auto", "--reason", WHY)
    stopped, high = apply(LOW_RISK), apply(HIGH_RISK)
    assert (stopped.lane, stopped.state) == (Lane.BORDERLINE, CaseState.IN_REVIEW)
    assert stopped.score.flags == {ScoreFlag.PAUSED}
    assert stopped.score.probability == before.score.probability
    assert high.lane is Lane.DECLINE_PROPOSED

    run("resume-auto", "--reason", FIXED)
    assert apply(LOW_RISK).lane is Lane.AUTO_APPROVE

    # Neither command touched what was decided or was waiting.
    assert reload(engine, before.reference) == before
    assert reload(engine, stopped.reference) == stopped
    events = event_types(engine)
    assert events.index("auto_approval_paused") < events.index("auto_approval_resumed")
    with Session(engine) as session:
        assert verify(SqlAuditLog(session), KEY).broken is None


Break = Callable[[Engine], None]


def drop_table(engine: Engine) -> None:
    execute(engine, "DROP TABLE auto_approval_switch")


def remove_rows(engine: Engine) -> None:
    execute(
        engine,
        "DROP TRIGGER auto_approval_switch_no_delete",
        "DELETE FROM auto_approval_switch",
    )


def damage_row(engine: Engine) -> None:
    execute(
        engine,
        "DROP TRIGGER auto_approval_switch_no_update",
        "UPDATE auto_approval_switch SET changed_by = ''",
    )


@pytest.mark.parametrize("damage", [drop_table, remove_rows, damage_row])
def test_an_unreadable_switch_counts_as_paused(
    client: TestClient, engine: Engine, apply: Apply, damage: Break
) -> None:
    damage(engine)

    decision = apply(LOW_RISK)

    assert (decision.lane, decision.state) == (Lane.BORDERLINE, CaseState.IN_REVIEW)
    url = "/v1/operations/auto-approval"
    answer = client.get(url, headers=bearer(staff_token(engine))).json()
    assert answer == {"paused": True, "reason": None, "since": None}


def test_a_stop_during_the_request_still_counts(
    engine: Engine, apply: Apply, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first look says "not paused". Somebody stops before the decision is written."""
    real, looks = applications.is_paused, []

    def look(session: Session) -> bool:
        looks.append(real(session))
        if len(looks) == 1:
            run("pause-auto", "--reason", WHY)
        return looks[-1]

    monkeypatch.setattr(applications, "is_paused", look)

    decision = apply(LOW_RISK)

    assert looks == [False, True, True]
    assert decision.lane is Lane.BORDERLINE
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM decisions")).scalar_one() == 1


def test_the_applicant_learns_only_that_a_person_is_looking(
    client: TestClient, engine: Engine
) -> None:
    run("pause-auto", "--reason", WHY)

    sent = submit(client, LOW_RISK).json()
    assert sent["status"] == "in_review"
    assert sent.keys() == {"reference", "access_code", "status"}
    credentials = {"reference": sent["reference"], "access_code": sent["access_code"]}
    token = client.post("/v1/auth/applicant", json=credentials).json()["token"]
    seen = client.get(f"/v1/applications/{sent['reference']}", headers=bearer(token))
    assert seen.json()["status"] == "in_review"
    assert "pause" not in seen.text
    assert_problem(
        client.get("/v1/operations/auto-approval", headers=bearer(token)), 403, "not_permitted"
    )


def test_a_paused_case_can_be_decided_and_replayed(
    client: TestClient, engine: Engine, bundle: Path, apply: Apply, anna: Officer
) -> None:
    run("pause-auto", "--reason", WHY)
    case = apply(LOW_RISK)
    [waiting] = anna.queue("?flag=paused")
    assert waiting["decision_id"] == str(case.id)
    anna.think(case.id, "approve")
    assert anna.decide(case.id, "approve").status_code == 200
    run("resume-auto", "--reason", FIXED)

    result = replay(engine, KEY, bundle.parent, case.id, by="test")

    assert result is not None
    assert result.differences == []


@pytest.mark.parametrize("command", ["pause-auto", "resume-auto"])
def test_a_reason_is_required(settings: None, engine: Engine, command: str) -> None:
    run(command, code=2)
    run(command, "--reason", "   too few   ", code=1)

    assert event_types(engine) == []


def test_the_history_of_the_switch_cannot_be_rewritten(settings: None, engine: Engine) -> None:
    run("pause-auto", "--reason", WHY)

    for statement in (
        "UPDATE auto_approval_switch SET paused = 0",
        "DELETE FROM auto_approval_switch",
        "INSERT OR REPLACE INTO auto_approval_switch SELECT id, 0, reason, changed_by, changed_at"
        " FROM auto_approval_switch WHERE id = 2",
    ):
        with pytest.raises(IntegrityError, match="insert only"):
            execute(engine, statement)


@pytest.mark.parametrize("who", [ANNA, Role.AUDITOR, Role.ADMIN])
def test_staff_see_a_banner_while_it_is_on(sign_in: SignIn, engine: Engine, who: str) -> None:
    start = EN["staff.stop.paused"].split("{")[0]
    assert start not in shown(sign_in(who))

    run("pause-auto", "--reason", WHY)
    page = sign_in(who)
    assert start in shown(page)
    assert any(WHY in line.value for line in page.text)

    drop_table(engine)
    assert EN["staff.stop.unknown"] in shown(sign_in(who))
    assert DE["staff.stop.unknown"] != EN["staff.stop.unknown"]
