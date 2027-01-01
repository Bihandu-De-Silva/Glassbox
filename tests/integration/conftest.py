"""A temporary database and a small model, trained once for the tests of the API."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from api_helpers import ANNA, AUDIT_KEY, BEN, CONFIGS, ROOT, Apply, Officer, reload, submit
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from staff_page import PASSWORD, SignIn, connect, enter, open_staff_page
from streamlit.testing.v1 import AppTest
from training import promote_candidate, small_candidate

from glassbox.api import create_app
from glassbox.api.staff import create_account, reset_password
from glassbox.domain import Decision, Role
from glassbox.store import create_database_engine, get_staff_account


@pytest.fixture(scope="session")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return promote_candidate(small_candidate(), tmp_path_factory.mktemp("model"))


@pytest.fixture
def database(tmp_path: Path) -> Path:
    return tmp_path / "test.sqlite3"


@pytest.fixture
def settings(bundle: Path, database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GLASSBOX_ENV", "demo")  # Invented customers trained this model.
    monkeypatch.setenv("GLASSBOX_AUDIT_KEY", AUDIT_KEY)
    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", str(bundle.parent))
    monkeypatch.setenv("GLASSBOX_DATABASE_URL", f"sqlite:///{database.as_posix()}")
    monkeypatch.delenv("GLASSBOX_BUNDLE_ID", raising=False)


@pytest.fixture
def engine(database: Path) -> Iterator[Engine]:
    config = Config(toml_file=ROOT / "pyproject.toml")
    config.attributes["database_url"] = f"sqlite:///{database.as_posix()}"
    command.upgrade(config, "head")
    engine = create_database_engine(config.attributes["database_url"])
    yield engine
    engine.dispose()


@pytest.fixture
def client(settings: None) -> Iterator[TestClient]:
    with TestClient(create_app(CONFIGS), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def anna(client: TestClient, engine: Engine) -> Officer:
    return Officer(client, engine, ANNA)


@pytest.fixture
def ben(client: TestClient, engine: Engine) -> Officer:
    return Officer(client, engine, BEN)


@pytest.fixture
def apply(client: TestClient, engine: Engine) -> Apply:
    def send(body: dict[str, object]) -> Decision:
        answer = submit(client, body)
        assert answer.status_code == 201
        return reload(engine, answer.json()["reference"])

    return send


@pytest.fixture
def sign_in(client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> SignIn:
    """Open the staff page as an officer with this name, or as `auditor` or `admin`."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("GLASSBOX_ENV", "production")  # Wins over a .env file on this machine.
    connect(monkeypatch, client)

    def sign_in(who: str) -> AppTest:
        role = Role(who) if who in Role else Role.OFFICER
        key = SecretStr(AUDIT_KEY)
        with Session(engine) as session:
            account = get_staff_account(session, who)
        if account is None:
            create_account(engine, key, who, role, PASSWORD, by="test")
        elif account.password_hash == "none":  # noqa: S105  # Only used through the API so far
            reset_password(engine, key, who, PASSWORD, by="test")
        page = open_staff_page()
        enter(page, who, PASSWORD)
        return page

    return sign_in
