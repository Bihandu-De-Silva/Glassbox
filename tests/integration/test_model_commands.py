"""The commands that measure and train models, on prepared synthetic data."""

import json
import shutil
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
from api_helpers import ROOT
from typer.testing import CliRunner

from glassbox.cli import app
from glassbox.config import load_feature_registry
from glassbox.data import splits
from glassbox.modeling.bundle import load_bundle
from glassbox.modeling.dataset import PARTS, load_dataset


@pytest.fixture(scope="module")
def workplace(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A folder with the configuration and prepared synthetic data, inside no clone."""
    folder = tmp_path_factory.mktemp("work")
    shutil.copytree(ROOT / "configs", folder / "configs")
    model = folder / "configs/model.yaml"
    text = model.read_text(encoding="utf-8")
    model.write_text(text.replace("trials: 50", "trials: 3"), encoding="utf-8")
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.chdir(folder)
        monkeypatch.setenv("GIT_DIR", str(ROOT / ".git"))  # The commands record their commit.
        monkeypatch.setenv("GIT_WORK_TREE", str(ROOT))
        run("data", "synth", "--rows", "5000")
        run("data", "prepare", "--source", "synthetic")
        yield folder


def run(*arguments: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == code, result.output
    return result.output


def test_the_test_split_stays_closed(workplace: Path) -> None:
    registry = load_feature_registry(workplace / "configs/features.yaml")
    data = load_dataset(workplace / "data/synthetic", registry)

    assert "test" not in PARTS
    assert not (workplace / "data/synthetic/splits" / splits._LOG).exists()
    assert sum(len(ids) for ids in data.parts.values()) == 4_500
    assert len(set().union(*data.parts.values())) == 4_500
    assert set(data.raw.columns) == set(registry.allowed_columns)


def test_baselines_are_measured_and_logged(workplace: Path) -> None:
    output = run("model", "baselines", "--source", "synthetic")

    assert "Measured on 500 rows, 22" in output  # The base rate beside the metrics
    assert "constant\n  roc_auc: 0.5000 (0.5000 to 0.5000)" in output
    assert "accuracy" not in output
    with closing(sqlite3.connect(workplace / "mlflow.db")) as database:
        roles = database.execute("SELECT value FROM tags WHERE key = 'role'").fetchall()
        kept = {name for (name,) in database.execute("SELECT DISTINCT key FROM tags")}
        settings = {name for (name,) in database.execute("SELECT DISTINCT key FROM params")}
    assert roles == [("baseline",)] * 2
    assert {"data_sha256", "split_train_sha256", "split_policy_sha256", "git_sha"} <= kept
    assert "split_test_sha256" not in kept
    assert {"seed", "months_late"} <= settings


def test_missing_data_and_an_unknown_source_give_a_short_error(workplace: Path) -> None:
    assert "no prepared data" in run("model", "baselines", "--source", "real", code=1)
    assert "no such source" in run("model", "baselines", "--source", "other", code=1)
    assert "no prepared data" in run("model", "train", "--source", "real", code=1)


def test_training_writes_a_bundle_with_its_origin_and_every_step(workplace: Path) -> None:
    output = run("model", "train", "--source", "synthetic")

    [folder] = (workplace / "bundles").iterdir()
    manifest = load_bundle(folder).manifest
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)  # noqa: S607
    assert manifest.git_sha == head.stdout.strip()
    assert folder.name == f"{manifest.created_at:%Y-%m-%d}_{manifest.git_sha[:7]}"
    assert set(manifest.versions) == {"python", "lightgbm", "numpy", "pandas", "scikit-learn"}
    metrics = json.loads((folder / "metrics.json").read_bytes())
    assert (metrics["source"], metrics["measured_on"], metrics["rows"]) == (
        "synthetic",
        "policy",
        500,
    )
    ladder = metrics["ladder"]
    assert set(ladder) == {"constant", "logistic_regression", "lightgbm"}
    assert ladder["lightgbm"]["roc_auc"]["low"] > ladder["constant"]["roc_auc"]["value"]
    assert ladder["lightgbm"]["log_loss"]["value"] < ladder["constant"]["log_loss"]["value"]
    gain = metrics["gain_over_logistic_regression"]["roc_auc"]
    steps = [ladder[name]["roc_auc"]["value"] for name in ("lightgbm", "logistic_regression")]
    assert gain["value"] == pytest.approx(steps[0] - steps[1])
    assert "lightgbm minus logistic_regression" in output
    with closing(sqlite3.connect(workplace / "mlflow.db")) as database:
        kept = {name for (name,) in database.execute("SELECT DISTINCT key FROM params")}
    assert {"num_leaves", "rounds"} <= kept


def test_training_outside_a_clone_is_refused(
    workplace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_WORK_TREE")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(workplace.parent))

    output = run("model", "train", "--source", "synthetic", "--out", "elsewhere", code=1)

    assert "Git commit" in output
    assert not (workplace / "elsewhere").exists()
