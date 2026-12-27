"""A temporary database and a small model, trained once for the tests of the API."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from api_helpers import AUDIT_KEY, CONFIGS, ROOT
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from glassbox.api import create_app
from glassbox.config import load_feature_registry, load_model_settings
from glassbox.data.synthetic import generate_applications
from glassbox.modeling.bundle import Provenance, write_bundle
from glassbox.modeling.train import train
from glassbox.store import create_database_engine


@pytest.fixture(scope="session")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    registry = load_feature_registry(CONFIGS / "features.yaml")
    applications = generate_applications(rows=3_000, seed=0)
    trained = train(applications, registry, load_model_settings(CONFIGS / "model.yaml"))
    return write_bundle(
        tmp_path_factory.mktemp("bundles"),
        model=trained.model,
        registry_yaml=(CONFIGS / "features.yaml").read_bytes(),
        policy_yaml=(CONFIGS / "policy.yaml").read_bytes(),
        metrics=trained.metrics,
        reference_stats=trained.reference_stats,
        provenance=Provenance(
            created_at=datetime(2027, 2, 14, tzinfo=UTC),
            git_sha="a1b2c3d" + "0" * 33,
            uncommitted_changes=False,
            data_sha256="0" * 64,
            versions={"python": "3.12"},
        ),
    )


@pytest.fixture
def database(tmp_path: Path) -> Path:
    return tmp_path / "test.sqlite3"


@pytest.fixture
def settings(bundle: Path, database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
