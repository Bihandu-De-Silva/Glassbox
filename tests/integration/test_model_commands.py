"""The commands that measure and train models, on prepared synthetic data."""

import json
import shutil
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest
from api_helpers import ROOT
from training import EXPLAINED, quick_settings, small_candidate
from typer.testing import CliRunner

from glassbox import promotion as promoting
from glassbox.cli import app
from glassbox.config import load_feature_registry
from glassbox.data import splits
from glassbox.fairness.mitigation import OPTIONS
from glassbox.modeling.bundle import BundleError, load_bundle
from glassbox.modeling.dataset import PARTS, load_dataset
from glassbox.modeling.train import search
from glassbox.pipeline import write_candidate


@pytest.fixture(scope="module")
def workplace(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A folder with the configuration and prepared synthetic data, inside no clone."""
    folder = tmp_path_factory.mktemp("work")
    shutil.copytree(ROOT / "configs", folder / "configs")
    shutil.copytree(ROOT / "locales", folder / "locales")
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

    [folder] = (workplace / "runs").glob("*/20*")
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

    output = run("model", "train", "--source", "synthetic", "--runs", "elsewhere", code=1)

    assert "Git commit" in output
    assert not (workplace / "elsewhere").exists()


def openings(folder: Path) -> list[dict[str, object]]:
    log = folder / "vault/openings.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_the_price_of_restraint_is_published_and_the_vault_logs_its_opening(
    workplace: Path,
) -> None:
    run("model", "train", "--source", "synthetic", "--runs", "for_benchmark")
    [folder] = (workplace / "for_benchmark").glob("*/20*")
    before = len(openings(workplace / "data/synthetic"))

    output = run("model", "benchmark", str(folder), "--source", "synthetic", "--docs", ".")

    assert "unrestricted minus the candidate" in output
    prices = json.loads((workplace / "price_of_restraint.json").read_bytes())
    assert prices["candidate_model_sha256"] == load_bundle(folder).manifest.files["model.txt"]
    for benchmark in prices["benchmarks"].values():
        for metric in ("roc_auc", "pr_auc", "expected_profit"):
            found = benchmark["minus_candidate"][metric]
            assert found["low"] <= found["value"] <= found["high"]
    opened = openings(workplace / "data/synthetic")[before:]
    # Everybody except the people of the `test` split
    assert [(one["reason"], one["rows"]) for one in opened] == [
        ("benchmark of the price of restraint", 4_500)
    ]
    with closing(sqlite3.connect(workplace / "mlflow.db")) as database:
        roles = database.execute("SELECT value FROM tags WHERE key = 'role'").fetchall()
    assert roles.count(("benchmark",)) == 4


def test_ways_to_reduce_unfairness_are_compared_and_never_promoted(workplace: Path) -> None:
    run("model", "train", "--source", "synthetic", "--runs", "for_study")
    [folder] = (workplace / "for_study").glob("*/20*")

    output = run("model", "mitigate", str(folder), "--source", "synthetic", "--docs", ".")

    assert "Wrote mitigation.svg" in output
    options = json.loads((workplace / "mitigation.json").read_bytes())["options"]
    assert set(options) == set(OPTIONS)
    assert options["baseline"]["profit_minus_baseline"]["value"] == 0
    assert len(options["without_proxies"]["details"]["removed"]) == 3
    assert 0 < options["exponentiated_gradient"]["details"]["share"] <= 1
    opened = openings(workplace / "data/synthetic")[-1]
    assert opened["reason"] == "study of ways to reduce unfairness"
    with closing(sqlite3.connect(workplace / "mlflow.db")) as database:
        found = database.execute(
            "SELECT run_uuid FROM tags WHERE key = 'role' AND value = 'mitigation'"
        ).fetchall()
    assert len(found) == len(OPTIONS)
    for (run_id,) in found:
        assert "a mitigation is never promoted" in run("model", "promote", run_id, code=1)


def test_the_comparison_with_dice_is_published(workplace: Path) -> None:
    run("model", "train", "--source", "synthetic", "--runs", "for_dice")
    [folder] = (workplace / "for_dice").glob("*/20*")
    options = ("--source", "synthetic", "--docs", ".", "--cases", "2")

    run("model", "compare-dice", str(folder), *options)

    found = json.loads((workplace / "dice_comparison.json").read_bytes())
    assert found["cases"] == 2
    assert found["source"] == "synthetic"
    assert found["candidate_model_sha256"] == load_bundle(folder).manifest.files["model.txt"]
    assert "no bundle" in run("model", "compare-dice", "nowhere", *options, code=1)


def test_a_model_with_protected_attributes_cannot_become_a_bundle(
    workplace: Path, tmp_path: Path
) -> None:
    candidate = small_candidate()
    data, rows = candidate.data, candidate.data.features.index
    everything = data.features.assign(SEX=1.0, AGE=30.0).loc[rows]
    tuned = search((everything, data.target), (everything, data.target), [0] * 17, quick_settings())
    model = replace(candidate.result.model, booster=tuned.booster)
    forbidden = replace(candidate, result=replace(candidate.result, model=model))

    with pytest.raises(BundleError, match="other features than the registry allows"):
        write_candidate(forbidden, tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_promotion_asks_for_a_reason_and_refuses_everything_but_candidates(
    workplace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The command always checks 500 explanations, which takes a minute.
    monkeypatch.setattr(promoting, "promote", partial(promoting.promote, cases=EXPLAINED))
    printed = run("model", "train", "--source", "synthetic", "--runs", "for_promotion")
    run_id = printed.split("glassbox model promote ")[1].strip()
    command = ("model", "promote", run_id, "--runs", "for_promotion")
    run("model", "baselines", "--source", "synthetic")
    with closing(sqlite3.connect(workplace / "mlflow.db")) as database:
        others = dict(
            database.execute("SELECT value, run_uuid FROM tags WHERE key = 'role'").fetchall()
        )

    for role in ("baseline", "benchmark"):
        assert f"a {role} is never promoted" in run("model", "promote", others[role], code=1)
    for unknown in ("0" * 32, "../../elsewhere"):
        assert "no run with this ID" in run("model", "promote", unknown, code=1)
    assert "needs a reason" in run(*command, "--rationale", " ", code=1)
    assert not (workplace / "bundles").exists() or not any((workplace / "bundles").iterdir())

    answer = CliRunner().invoke(app, command, input="Good enough for the demo\nFew people\n")

    assert answer.exit_code == 0, answer.output
    for line in ("performance", "calibration", "replay", "fairness", "explanations"):
        assert line in answer.output
    [bundle] = (workplace / "bundles").iterdir()
    promotion = load_bundle(bundle).manifest.promotion
    assert promotion is not None
    assert promotion.rationale == "Good enough for the demo"
    assert promotion.warnings
    assert promotion.acknowledgement == "Few people"
