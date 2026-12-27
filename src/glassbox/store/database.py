"""Open the app database with the protections the rest of the code relies on."""

import sqlite3

from sqlalchemy import Engine, create_engine, event


def create_database_engine(url: str) -> Engine:
    """Create the engine of the service, the migrations and the tests.

    A database opened any other way does not enforce foreign keys.
    """
    # An error message must not repeat what an applicant submitted.
    engine = create_engine(url, hide_parameters=True)
    if engine.dialect.name == "sqlite":  # PostgreSQL needs neither setting.
        event.listen(engine, "connect", _prepare_sqlite)
    return engine


def _prepare_sqlite(connection: sqlite3.Connection, _record: object) -> None:
    connection.autocommit = True  # SQLite ignores both settings inside a transaction.
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    # From here on everything runs in a transaction, including changes to the schema. The older
    # default of Python would commit those one by one, and leave half a migration after an error.
    connection.autocommit = False
