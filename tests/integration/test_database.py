"""The database keeps its own rules. Most tests use raw SQL, as a faulty API or a person would."""

from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta, timezone
from itertools import product
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine, inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from glassbox.api.cases import CaseMovedError, take_step
from glassbox.audit import verify
from glassbox.domain import (
    AccountHistory,
    Application,
    CaseState,
    Contest,
    ContestState,
    Decision,
    Lane,
    Month,
    Score,
    ScoreFlag,
)
from glassbox.policy import Action
from glassbox.policy.states import TRANSITIONS
from glassbox.store import (
    SqlAuditLog,
    add_application,
    add_contest,
    add_decision,
    close_contest,
    create_database_engine,
    get_account_history,
    get_application,
    get_decision,
)
from glassbox.store.models import Base

ROOT = Path(__file__).parents[2]
REFERENCE = "GBX-7K2M-9QPD"
KEY = SecretStr("the-key-of-this-test-and-of-nothing-else")
NOON = datetime(2027, 1, 1, 12, tzinfo=UTC)

DECISION = {
    "id": UUID(int=1).hex,
    "reference": REFERENCE,
    "probability": 0.3,
    "flags": "",
    "bundle_id": "2027-02-14_a1b2c3d",
    "lane": "decline_proposed",
    "state": "in_review",
    "policy_version": "1",
    "reviewer_id": None,
    "created_at": "2027-01-01 12:00:00",
}
EVENT = {
    "sequence": 1,
    "type": "decision_recorded",
    "decision_id": None,
    "payload_hmac": "a" * 64,
    "previous_hash": "0" * 64,
    "hash": "b" * 64,
    "occurred_at": "2027-01-01 12:00:00",
}


def migrations(url: str) -> Config:
    config = Config(toml_file=ROOT / "pyproject.toml")
    config.attributes["database_url"] = url
    return config


@pytest.fixture
def url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'test.sqlite3').as_posix()}"


@pytest.fixture
def engine(url: str) -> Iterator[Engine]:
    command.upgrade(migrations(url), "head")
    engine = create_database_engine(url)
    yield engine
    engine.dispose()


def insert(engine: Engine, table: str, values: dict[str, Any], verb: str = "INSERT") -> None:
    columns = ", ".join(values)
    parameters = ", ".join(f":{name}" for name in values)
    statement = f"{verb} INTO {table} ({columns}) VALUES ({parameters})"
    with engine.begin() as connection:
        connection.execute(text(statement), values)


def run(engine: Engine, statement: str) -> Any:
    with engine.begin() as connection:
        result = connection.execute(text(statement))
        return result.scalar() if result.returns_rows else None


def schema(engine: Engine) -> dict[str, str]:
    """The SQL of every table and index, as SQLite stores it."""
    query = (
        "SELECT name, sql FROM sqlite_master WHERE type <> 'trigger' AND name NOT LIKE '%alembic%'"
    )
    with engine.connect() as connection:
        # A table that a migration changed has quotes and line breaks in other places.
        return {
            name: " ".join((sql or "").replace('"', "").split())
            for name, sql in connection.execute(text(query))
        }


def make_decision(**changes: Any) -> Decision:
    values = {
        "id": UUID(int=1),
        "reference": REFERENCE,
        "score": Score(probability=0.3, bundle_id="2027-02-14_a1b2c3d"),
        "lane": Lane.DECLINE_PROPOSED,
        "state": CaseState.IN_REVIEW,
        "policy_version": "1",
        "created_at": NOON,
    }
    return Decision.model_validate(values | changes)


def make_application() -> Application:
    return Application(account_id="SAMPLE-01", requested_limit=60_000.0)


def make_history() -> AccountHistory:
    months = [Month(bill=100.5 - n, payment=float(n), months_late=0.0) for n in range(6)]
    return AccountHistory(current_limit=50_000.0, months=tuple(months))


def save_application(session: Session, created_at: datetime = NOON) -> None:
    add_application(
        session,
        REFERENCE,
        make_application(),
        make_history(),
        access_code_hash="hash",
        idempotency_key_hash="c" * 64,
        created_at=created_at,
    )


# Migrations


def test_models_match_the_migrations(engine: Engine, tmp_path: Path) -> None:
    from_models = create_database_engine(f"sqlite:///{(tmp_path / 'models.sqlite3').as_posix()}")
    Base.metadata.create_all(from_models)

    assert schema(engine) == schema(from_models)
    from_models.dispose()


def test_downgrade_removes_everything_and_upgrade_brings_it_back(engine: Engine, url: str) -> None:
    before = schema(engine)

    command.downgrade(migrations(url), "base")
    assert schema(engine) == {}

    command.upgrade(migrations(url), "head")
    assert schema(engine) == before


@pytest.mark.parametrize(
    ("before", "message"),
    [("0002", "fields of the earlier dataset"), ("0003", "without the six months of history")],
)
def test_an_application_with_other_fields_is_not_carried_over(
    engine: Engine, url: str, before: str, message: str
) -> None:
    command.downgrade(migrations(url), before)
    insert(engine, "decisions", DECISION)
    earlier = {"reference": REFERENCE, "submitted": "{}", "access_code_hash": "hash"}
    earlier |= {"idempotency_key_hash": "c" * 64, "created_at": "2027-01-01 12:00:00"}
    insert(engine, "applications", earlier)

    with pytest.raises(ValueError, match=rf"{message}\..* data/demo"):
        command.upgrade(migrations(url), "head")

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == before
        assert connection.scalar(text("SELECT count(*) FROM applications")) == 1


def test_migrations_use_the_address_from_the_settings(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GLASSBOX_DATABASE_URL", url)
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", "k" * 32)

    command.upgrade(Config(toml_file=ROOT / "pyproject.toml"), "head")

    engine = create_database_engine(url)
    assert {"applications", "decisions", "audit_events"} <= set(inspect(engine).get_table_names())
    engine.dispose()


@pytest.mark.parametrize("table", Base.metadata.sorted_tables, ids=lambda table: table.name)
def test_tables_can_be_written_for_postgresql(table: Any) -> None:
    assert "CREATE TABLE" in str(CreateTable(table).compile(dialect=postgresql.dialect()))


# Connections


def test_every_connection_enforces_foreign_keys_and_uses_wal(engine: Engine) -> None:
    with engine.connect() as first, engine.connect() as second:
        for connection in (first, second):
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
            assert connection.scalar(text("PRAGMA journal_mode")) == "wal"


def test_a_schema_change_can_be_undone(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.execute(text("CREATE TABLE half_done (id INTEGER)"))
        connection.rollback()

    assert "half_done" not in inspect(engine).get_table_names()


def test_error_text_does_not_repeat_what_was_submitted(engine: Engine) -> None:
    with pytest.raises(IntegrityError) as caught:
        insert(engine, "decisions", DECISION | {"probability": 987.654})

    assert "987.654" not in str(caught.value)


# Decisions


@pytest.mark.oversight
@pytest.mark.parametrize("state", ["final_declined", "contested", "final_upheld"])
@pytest.mark.parametrize("reviewer", [None, ""])
def test_decline_without_reviewer_is_rejected(
    engine: Engine, state: str, reviewer: str | None
) -> None:
    with pytest.raises(IntegrityError, match="decline_needs_reviewer"):
        insert(engine, "decisions", DECISION | {"state": state, "reviewer_id": reviewer})


@pytest.mark.oversight
def test_existing_decision_cannot_be_declined_without_reviewer(engine: Engine) -> None:
    insert(engine, "decisions", DECISION)

    with pytest.raises(IntegrityError, match="decline_needs_reviewer"):
        run(engine, "UPDATE decisions SET state = 'final_declined'")

    run(engine, "UPDATE decisions SET state = 'final_declined', reviewer_id = 'officer-1'")
    assert run(engine, "SELECT state FROM decisions") == "final_declined"


@pytest.mark.oversight
def test_a_case_takes_only_the_steps_of_the_state_machine(engine: Engine) -> None:
    for rule in ("decisions_contest_recorded", "decisions_contest_decided"):
        run(engine, f"DROP TRIGGER {rule}")  # What a contest needs is tested in test_contests.py.
    allowed = {(state, reached) for (state, _), reached in TRANSITIONS.items()}
    change = text("UPDATE decisions SET state = :after WHERE id = :id")
    for number, (before, after) in enumerate(product(CaseState, CaseState)):
        own = {"id": UUID(int=number).hex, "reference": f"GBX-0000-{number:04}"}
        case = DECISION | own | {"state": before, "reviewer_id": "officer-1"}
        insert(engine, "decisions", case)

        possible = before == after or (before, after) in allowed
        with nullcontext() if possible else pytest.raises(IntegrityError, match="this step"):
            with engine.begin() as connection:
                connection.execute(change, {"after": after, "id": own["id"]})


def test_decisions_from_before_the_state_machine_are_kept(engine: Engine, url: str) -> None:
    command.downgrade(migrations(url), "0005")
    insert(engine, "decisions", DECISION | {"state": "final_declined", "reviewer_id": "officer-1"})

    command.upgrade(migrations(url), "head")

    assert run(engine, "SELECT state FROM decisions") == "final_declined"


# Two people at once


def test_two_people_cannot_both_decide(engine: Engine) -> None:
    decision = make_decision()
    with Session(engine) as session, session.begin():
        add_decision(session, decision)

    with Session(engine) as session, session.begin():
        first = take_step(session, KEY, decision, Action.APPROVE, by="officer-1", now=NOON)
    # The second one read the case before the first one decided.
    with pytest.raises(CaseMovedError), Session(engine) as session, session.begin():
        take_step(session, KEY, decision, Action.DECLINE, by="officer-2", now=NOON)

    assert first.reviewer_id == "officer-1"
    with Session(engine) as session:
        assert get_decision(session, REFERENCE) == first
    assert run(engine, "SELECT count(*) FROM audit_events WHERE type = 'state_changed'") == 1


def test_every_step_is_in_the_audit_log_and_keeps_the_first_reviewer(engine: Engine) -> None:
    decision = make_decision()
    contest = Contest(
        decision_id=decision.id, statement="", first_officer="officer-1", created_at=NOON
    )
    with Session(engine) as session, session.begin():
        add_decision(session, decision)
        for action, by in (
            (Action.DECLINE, "officer-1"),
            (Action.CONTEST, "applicant"),
            (Action.UPHOLD, "officer-2"),
        ):
            if action is Action.CONTEST:
                add_contest(session, contest)
            if action is Action.UPHOLD:
                state = ContestState.UPHELD
                assert close_contest(session, decision.id, officer=by, state=state, now=NOON)
            decision = take_step(session, KEY, decision, action, by=by, now=NOON)

    assert (decision.state, decision.reviewer_id) == (CaseState.FINAL_UPHELD, "officer-1")
    assert run(engine, "SELECT count(*) FROM audit_events WHERE type = 'state_changed'") == 3
    with Session(engine) as session:
        assert verify(SqlAuditLog(session), KEY).broken is None


@pytest.mark.oversight
def test_database_and_domain_agree_on_every_combination(engine: Engine) -> None:
    combinations = product(Lane, CaseState, [None, "officer-1"], [None, *ScoreFlag])
    for number, (lane, state, reviewer, flag) in enumerate(combinations):
        score = Score(probability=0.3, bundle_id="b", flags=frozenset([flag] if flag else []))
        try:
            make_decision(lane=lane, state=state, reviewer_id=reviewer, score=score)
            valid = True
        except ValidationError:
            valid = False
        row = DECISION | {
            "id": UUID(int=number).hex,
            "reference": f"GBX-0000-{number:04}",
            "lane": lane.value,
            "state": state.value,
            "reviewer_id": reviewer,
            "flags": flag.value if flag else "",
        }
        try:
            insert(engine, "decisions", row)
            accepted = True
        except IntegrityError:
            accepted = False
        assert accepted == valid, (lane, state, reviewer, flag)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("probability", -0.01),
        ("probability", 1.01),
        ("probability", None),
        ("lane", "auto_decline"),
        ("state", "declined"),
    ],
)
def test_impossible_value_is_rejected(engine: Engine, column: str, value: object) -> None:
    with pytest.raises(IntegrityError):
        insert(engine, "decisions", DECISION | {column: value})


def test_reference_is_used_once(engine: Engine) -> None:
    insert(engine, "decisions", DECISION)

    with pytest.raises(IntegrityError, match="UNIQUE"):
        insert(engine, "decisions", DECISION | {"id": UUID(int=2).hex})


# Audit events


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET type = 'changed'",
        "UPDATE audit_events SET sequence = 7",
        "DELETE FROM audit_events",
    ],
)
def test_audit_event_cannot_be_changed_or_deleted(engine: Engine, statement: str) -> None:
    insert(engine, "audit_events", EVENT)

    with pytest.raises(IntegrityError, match="audit_events is insert only"):
        run(engine, statement)

    assert run(engine, "SELECT type FROM audit_events WHERE sequence = 1") == EVENT["type"]


def test_audit_event_cannot_be_replaced(engine: Engine) -> None:
    insert(engine, "audit_events", EVENT)

    with pytest.raises(IntegrityError, match="audit_events is insert only"):
        insert(engine, "audit_events", EVENT | {"type": "changed"}, verb="INSERT OR REPLACE")

    assert run(engine, "SELECT type FROM audit_events") == EVENT["type"]


def test_audit_event_needs_an_existing_decision(engine: Engine) -> None:
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        insert(engine, "audit_events", EVENT | {"decision_id": UUID(int=9).hex})


def test_erasing_an_application_keeps_the_decision_and_its_events(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        add_decision(session, make_decision())
        save_application(session)
    insert(engine, "audit_events", EVENT | {"decision_id": DECISION["id"]})

    run(engine, "DELETE FROM applications")

    with Session(engine) as session:
        assert get_application(session, REFERENCE) is None
        assert get_account_history(session, REFERENCE) is None
        assert get_decision(session, REFERENCE) == make_decision()
    assert run(engine, "SELECT count(*) FROM audit_events") == 1


# Repository functions


@pytest.mark.parametrize(
    "decision",
    [
        make_decision(),
        make_decision(state=CaseState.FINAL_DECLINED, reviewer_id="officer-1"),
        make_decision(
            score=Score(probability=0.1234567890123, bundle_id="b", flags=frozenset(ScoreFlag))
        ),
        make_decision(created_at=NOON.astimezone(timezone(timedelta(hours=2)))),
    ],
    ids=["open", "declined", "flagged", "other time zone"],
)
def test_decision_comes_back_unchanged(engine: Engine, decision: Decision) -> None:
    with Session(engine) as session, session.begin():
        add_decision(session, decision)

    with Session(engine) as session:
        stored = get_decision(session, REFERENCE)

    assert stored == decision
    assert stored is not None
    assert stored.created_at.tzinfo is UTC


def test_application_comes_back_unchanged(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        add_decision(session, make_decision())
        save_application(session)

    with Session(engine) as session:
        assert get_application(session, REFERENCE) == make_application()
        assert get_account_history(session, REFERENCE) == make_history()


def test_unknown_reference_gives_nothing(engine: Engine) -> None:
    with Session(engine) as session:
        assert get_decision(session, REFERENCE) is None
        assert get_application(session, REFERENCE) is None
        assert get_account_history(session, REFERENCE) is None


def test_application_without_decision_is_rejected(engine: Engine) -> None:
    with Session(engine) as session, pytest.raises(IntegrityError, match="FOREIGN KEY"):
        save_application(session)


def test_repository_functions_leave_the_commit_to_the_caller(engine: Engine) -> None:
    with Session(engine) as session:
        add_decision(session, make_decision())
        save_application(session)
        session.rollback()

    assert run(engine, "SELECT count(*) FROM decisions") == 0
    assert run(engine, "SELECT count(*) FROM applications") == 0


def test_time_without_a_zone_is_rejected(engine: Engine) -> None:
    with Session(engine) as session:
        add_decision(session, make_decision())
        with pytest.raises(StatementError, match="time zone"):
            save_application(session, created_at=datetime(2027, 1, 1))
