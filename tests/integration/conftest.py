"""A temporary database and a small model, trained once for the tests of the API."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from api_helpers import ANNA, AUDIT_KEY, BEN, CONFIGS, ROOT, Apply, Officer, reload, submit
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from training import promote_candidate, small_candidate

from glassbox.api import create_app
from glassbox.domain import Decision
from glassbox.store import create_database_engine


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
