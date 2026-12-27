"""Whoever changes the audit log is noticed, also with the triggers gone and the file in hand."""

import hashlib
import hmac
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typer.testing import CliRunner, Result

from glassbox.audit import Anchor, Verification, append, verify
from glassbox.cli import app
from glassbox.domain import AuditEvent, CaseState, Decision, Lane, Score
from glassbox.store import SqlAuditLog, add_decision, create_database_engine

ROOT = Path(__file__).parents[2]
KEY = SecretStr("the-key-of-this-test-and-of-nothing-else")
OTHER_KEY = SecretStr("a-key-that-an-attacker-has-to-make-up")
NOON = datetime(2027, 1, 1, 12, tzinfo=UTC)
DECISION = UUID(int=0xABC)
SECRET_INCOME = 31_234.56
TRIGGERS = ("no_update", "no_delete", "no_replace")


@pytest.fixture
def url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'test.sqlite3').as_posix()}"


@pytest.fixture
def engine(url: str) -> Iterator[Engine]:
    config = Config(toml_file=ROOT / "pyproject.toml")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    engine = create_database_engine(url)
    yield engine
    engine.dispose()


def write(engine: Engine, count: int, key: SecretStr = KEY) -> list[AuditEvent]:
    with Session(engine) as session, session.begin():
        return [
            append(
                SqlAuditLog(session),
                key,
                event_type="letter_sent",
                payload={"number": number},
                occurred_at=NOON + timedelta(minutes=number),
            )
            for number in range(count)
        ]


def append_one(engine: Engine, event_type: str) -> AuditEvent:
    with Session(engine) as session, session.begin():
        log = SqlAuditLog(session)
        return append(log, KEY, event_type=event_type, payload={}, occurred_at=NOON)


@pytest.fixture
def chain(engine: Engine) -> list[AuditEvent]:
    """Five events, the third about a decision, in a file whose triggers have been removed."""
    with Session(engine) as session, session.begin():
        add_decision(
            session,
            Decision(
                id=DECISION,
                reference="GBX-7K2M-9QPD",
                score=Score(probability=0.3, bundle_id="2027-02-14_a1b2c3d"),
                lane=Lane.BORDERLINE,
                state=CaseState.IN_REVIEW,
                policy_version="1",
                created_at=NOON,
            ),
        )
    write(engine, 2)
    with Session(engine) as session, session.begin():
        append(
            SqlAuditLog(session),
            KEY,
            event_type="decision_recorded",
            payload={"income": SECRET_INCOME},
            occurred_at=NOON,
            decision_id=DECISION,
        )
    write(engine, 2)
    tamper(engine, *(f"DROP TRIGGER audit_events_{name}" for name in TRIGGERS))
    with Session(engine) as session:
        return [event for _, event in SqlAuditLog(session).events() if event is not None]


def tamper(engine: Engine, *statements: str) -> None:
    with engine.connect() as connection:
        connection.execute(text("ROLLBACK"))  # Foreign keys can only be turned off outside one.
        connection.execute(text("PRAGMA foreign_keys = OFF"))
        connection.execute(text("BEGIN"))
        for statement in statements:
            connection.execute(text(statement))
        connection.commit()
        connection.invalidate()


def check(engine: Engine, key: SecretStr = KEY, anchor: Anchor | None = None) -> Verification:
    with Session(engine) as session:
        return verify(SqlAuditLog(session), key, anchor)


def broken_at(engine: Engine, key: SecretStr = KEY, anchor: Anchor | None = None) -> int | None:
    broken = check(engine, key, anchor).broken
    return None if broken is None else broken.sequence


# Writing


def test_untouched_chain_passes(engine: Engine, chain: list[AuditEvent]) -> None:
    assert [event.sequence for event in chain] == [1, 2, 3, 4, 5]
    assert check(engine) == Verification(Anchor(5, chain[-1].hash), None)


def test_empty_log_passes_and_has_no_anchor(engine: Engine) -> None:
    assert check(engine) == Verification(None, None)


def test_append_returns_what_was_stored(engine: Engine) -> None:
    written = write(engine, 3)

    with Session(engine) as session:
        assert list(SqlAuditLog(session).events()) == [(e.sequence, e) for e in written]


def test_hash_follows_the_formula_of_the_specification(engine: Engine) -> None:
    """Computed by hand, because a change to the format would break every log that exists."""

    def keyed_hash(message: str) -> str:
        return hmac.new(
            KEY.get_secret_value().encode(), message.encode(), hashlib.sha256
        ).hexdigest()

    first, second = write(engine, 2)

    assert first.previous_hash == "0" * 64
    assert second.previous_hash == first.hash
    assert second.payload_hmac == keyed_hash('{"number":1}')
    assert second.hash == keyed_hash(
        first.hash
        + '{"decision_id":null,"occurred_at":"2027-01-01T12:01:00.000000Z",'
        + f'"payload_hmac":"{second.payload_hmac}","sequence":2,"type":"letter_sent"}}'
    )


def test_append_belongs_to_the_transaction_of_the_caller(engine: Engine) -> None:
    write(engine, 1)
    with Session(engine) as session:
        append(SqlAuditLog(session), KEY, event_type="x", payload={}, occurred_at=NOON)
        session.rollback()

    verification = check(engine)
    assert verification.last is not None
    assert verification.last.sequence == 1


def test_payload_is_stored_only_as_a_hash_that_needs_the_key(
    engine: Engine, chain: list[AuditEvent], tmp_path: Path
) -> None:
    files = b"".join(path.read_bytes() for path in tmp_path.glob("test.sqlite3*"))
    assert chain[2].payload_hmac.encode() in files
    assert str(SECRET_INCOME).encode() not in files

    hashes = []
    for key in (KEY, OTHER_KEY):
        with Session(engine) as session:
            event = append(
                SqlAuditLog(session),
                key,
                event_type="decision_recorded",
                payload={"income": SECRET_INCOME},
                occurred_at=NOON,
            )
            hashes.append(event.payload_hmac)
    assert hashes[0] == chain[2].payload_hmac != hashes[1]


def test_simultaneous_writers_take_turns(engine: Engine) -> None:
    writers = 8
    start = threading.Barrier(writers)
    errors: list[Exception] = []

    def writer() -> None:
        try:
            start.wait()
            write(engine, 3)
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=writer) for _ in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    verification = check(engine)
    assert verification.broken is None
    assert verification.last is not None
    assert verification.last.sequence == writers * 3


def test_taken_position_is_refused(engine: Engine) -> None:
    (event,) = write(engine, 1)

    with Session(engine) as session, pytest.raises(IntegrityError):
        SqlAuditLog(session).add(event)


def test_nothing_is_appended_to_an_entry_that_cannot_be_read(
    engine: Engine, chain: list[AuditEvent]
) -> None:
    tamper(engine, "UPDATE audit_events SET hash = 'none' WHERE sequence = 5")

    with pytest.raises(ValueError, match="entry 5 cannot be read"):
        write(engine, 1)


# Tampering


@pytest.mark.parametrize(
    "change",
    [
        "type = 'decision_erased'",
        "decision_id = NULL",
        "decision_id = '00000000000000000000000000000001'",
        "occurred_at = '2027-01-01 12:00:00.000001'",
        f"payload_hmac = '{'a' * 64}'",
        f"previous_hash = '{'a' * 64}'",
        f"hash = '{'a' * 64}'",
        # The same meaning, but a search for the original value no longer finds the row
        "decision_id = upper(decision_id)",
        "occurred_at = '2027-01-01T12:00:00Z'",
        "type = CAST(type AS BLOB)",
        # No meaning at all
        "decision_id = 'x'",
        "occurred_at = 'yesterday'",
        "occurred_at = 5",
        "occurred_at = '0001-01-01 00:00:00+23:00'",
        "type = ''",
        "type = CAST(x'ff' AS TEXT)",
        "hash = ''",
    ],
)
def test_edited_entry_is_named(engine: Engine, chain: list[AuditEvent], change: str) -> None:
    tamper(engine, f"UPDATE audit_events SET {change} WHERE sequence = 3")  # noqa: S608

    assert broken_at(engine) == 3


@pytest.mark.parametrize("sequence", [1, 3, 4])
def test_removed_entry_is_named(engine: Engine, chain: list[AuditEvent], sequence: int) -> None:
    tamper(engine, f"DELETE FROM audit_events WHERE sequence = {sequence}")  # noqa: S608

    assert broken_at(engine) == sequence


def test_removed_entry_is_named_after_closing_the_gap(
    engine: Engine, chain: list[AuditEvent]
) -> None:
    tamper(
        engine,
        "DELETE FROM audit_events WHERE sequence = 3",
        "UPDATE audit_events SET sequence = 3 WHERE sequence = 4",
        "UPDATE audit_events SET sequence = 4 WHERE sequence = 5",
    )

    assert broken_at(engine) == 3


COPY = (
    "INSERT INTO audit_events SELECT {new}, type, decision_id, payload_hmac, previous_hash, hash,"
    " occurred_at FROM audit_events WHERE sequence = {old}"
)


def test_inserted_entry_is_named(engine: Engine, chain: list[AuditEvent]) -> None:
    tamper(
        engine,
        "UPDATE audit_events SET sequence = 6 WHERE sequence = 5",
        "UPDATE audit_events SET sequence = 5 WHERE sequence = 4",
        COPY.format(new=4, old=2),
    )

    assert broken_at(engine) == 4


@pytest.mark.parametrize("new", [6, 0, -1])
def test_entry_added_at_either_end_is_named(
    engine: Engine, chain: list[AuditEvent], new: int
) -> None:
    tamper(engine, COPY.format(new=new, old=2))

    assert broken_at(engine) == new


def test_reordered_entries_are_named(engine: Engine, chain: list[AuditEvent]) -> None:
    tamper(
        engine,
        "UPDATE audit_events SET sequence = 99 WHERE sequence = 2",
        "UPDATE audit_events SET sequence = 2 WHERE sequence = 4",
        "UPDATE audit_events SET sequence = 4 WHERE sequence = 99",
    )

    assert broken_at(engine) == 2


def test_genuine_entry_from_another_copy_of_the_log_is_named(engine: Engine) -> None:
    """A restored backup that went on by itself has valid entries, but they belong to its chain."""
    write(engine, 1)
    original = append_one(engine, "original")
    tamper(
        engine,
        *(f"DROP TRIGGER audit_events_{name}" for name in TRIGGERS),
        "DELETE FROM audit_events",
    )
    append_one(engine, "another history")
    append_one(engine, "another history")
    tamper(
        engine,
        f"UPDATE audit_events SET type = 'original', payload_hmac = '{original.payload_hmac}',"  # noqa: S608
        f" hash = '{original.hash}' WHERE sequence = 2",
    )

    assert broken_at(engine) == 2


def test_chain_written_with_another_key_fails(engine: Engine) -> None:
    write(engine, 2, OTHER_KEY)

    assert broken_at(engine) == 1


# What only an anchor reveals


def test_removed_end_needs_an_anchor(engine: Engine, chain: list[AuditEvent]) -> None:
    anchor = check(engine).last
    tamper(engine, "DELETE FROM audit_events WHERE sequence > 3")

    assert broken_at(engine) is None
    assert broken_at(engine, anchor=anchor) == 4


def test_removing_everything_needs_an_anchor(engine: Engine, chain: list[AuditEvent]) -> None:
    anchor = check(engine).last
    tamper(engine, "DELETE FROM audit_events")

    assert broken_at(engine) is None
    assert broken_at(engine, anchor=anchor) == 1


def test_chain_rebuilt_with_the_key_needs_an_anchor(engine: Engine) -> None:
    write(engine, 3)
    anchor = check(engine).last
    tamper(
        engine,
        "DROP TRIGGER audit_events_no_delete",
        "DELETE FROM audit_events WHERE sequence > 1",
    )
    write(engine, 4)

    assert broken_at(engine) is None
    assert broken_at(engine, anchor=anchor) == 3


def test_anchor_still_fits_after_more_events(engine: Engine) -> None:
    write(engine, 2)
    anchor = check(engine).last
    write(engine, 2)

    assert check(engine, anchor=anchor).broken is None


# The command


@pytest.fixture
def audit(url: str, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    monkeypatch.setenv("GLASSBOX_DATABASE_URL", url)
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", KEY.get_secret_value())

    def run(*arguments: str) -> Result:
        configs = ["--configs", str(ROOT / "configs")]
        result = CliRunner().invoke(app, ["audit", *arguments, *configs])
        assert KEY.get_secret_value() not in result.output
        assert result.exception is None or isinstance(result.exception, SystemExit)
        return result

    return run


def test_command_prints_an_anchor_and_checks_against_it(
    engine: Engine, chain: list[AuditEvent], audit: Callable[..., Result]
) -> None:
    printed = audit("anchor")
    assert printed.exit_code == 0
    assert printed.output == f"5:{chain[-1].hash}\n"

    anchor = printed.output.strip()
    assert audit("verify").output == "The audit chain is intact: 5 entries.\n"
    assert audit("verify", "--anchor", anchor).exit_code == 0

    tamper(engine, "DELETE FROM audit_events WHERE sequence = 5")
    assert audit("verify").exit_code == 0
    failed = audit("verify", "--anchor", anchor)
    assert failed.exit_code == 1
    assert "entry 5" in failed.output


def test_command_names_the_first_broken_entry(
    engine: Engine, chain: list[AuditEvent], audit: Callable[..., Result]
) -> None:
    tamper(engine, "UPDATE audit_events SET type = 'x' WHERE sequence IN (2, 4)")

    for name in ("verify", "anchor"):
        result = audit(name)
        assert result.exit_code == 1
        assert "broken at entry 2" in result.output


def test_empty_log_has_nothing_to_anchor(engine: Engine, audit: Callable[..., Result]) -> None:
    assert audit("verify").output == "The audit chain is intact: 0 entries.\n"
    result = audit("anchor")
    assert result.exit_code == 1
    assert "empty" in result.output


@pytest.mark.parametrize("anchor", ["5", "0:" + "a" * 64, "5:abc", "5:" + "A" * 64, "x"])
def test_malformed_anchor_is_refused(
    engine: Engine, audit: Callable[..., Result], anchor: str
) -> None:
    result = audit("verify", "--anchor", anchor)

    assert result.exit_code == 2
    assert "anchor" in result.output


def test_missing_database_is_reported_and_not_created(
    audit: Callable[..., Result], tmp_path: Path
) -> None:
    result = audit("verify")

    assert result.exit_code == 1
    assert "alembic upgrade head" in result.output
    assert list(tmp_path.iterdir()) == []


def test_database_without_tables_is_reported(audit: Callable[..., Result], tmp_path: Path) -> None:
    (tmp_path / "test.sqlite3").touch()

    result = audit("verify")

    assert result.exit_code == 1
    assert "alembic upgrade head" in result.output


def test_missing_key_is_reported(
    engine: Engine, audit: Callable[..., Result], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", "too-short")

    result = audit("verify")

    assert result.exit_code == 1
    assert "GLASSBOX_AUDIT_KEY" in result.output
    assert "too-short" not in result.output
