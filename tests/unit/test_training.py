"""Training is reproducible, uses separate rows for each step and never sees gender or age."""

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from glassbox.cli import app
from glassbox.config import ConfigError, load_feature_registry, load_model_settings
from glassbox.data.columns import LABEL
from glassbox.data.synthetic import generate_customers, write_customers
from glassbox.features import build_features
from glassbox.modeling import train as training
from glassbox.modeling.bundle import load_bundle

ROOT = Path(__file__).parents[2]
CONFIGS = ROOT / "configs"
REGISTRY = load_feature_registry(CONFIGS / "features.yaml")
SETTINGS = load_model_settings(CONFIGS / "model.yaml")
CUSTOMERS = generate_customers(rows=10_000, seed=0)


@pytest.fixture(scope="module")
def result() -> training.TrainingResult:
    return training.train(CUSTOMERS, REGISTRY, SETTINGS)


def run(*arguments: str | Path) -> tuple[int, str]:
    result = CliRunner().invoke(app, ["model", "train", *map(str, arguments)])
    return result.exit_code, result.output


def test_model_beats_the_constant_prediction(result: training.TrainingResult) -> None:
    metrics = result.metrics

    assert metrics["roc_auc"] > 0.65
    assert metrics["brier_score"] < metrics["brier_score_constant"]
    assert metrics["log_loss"] < metrics["log_loss_constant"]


def test_same_seed_gives_the_same_metrics_and_another_seed_does_not(
    result: training.TrainingResult,
) -> None:
    again = training.train(CUSTOMERS, REGISTRY, SETTINGS)
    other = training.train(CUSTOMERS, REGISTRY, SETTINGS.model_copy(update={"seed": 1}))

    assert again.metrics == pytest.approx(result.metrics, abs=5e-5)
    assert other.metrics["roc_auc"] != result.metrics["roc_auc"]


def test_each_row_has_one_purpose_and_each_part_the_same_base_rate() -> None:
    target = CUSTOMERS[LABEL]

    parts = training._split(target, SETTINGS)

    assert [len(part) for part in parts] == [6_000, 2_000, 2_000]
    assert set().union(*parts) == set(target.index)
    for part in parts:
        assert target.loc[part].mean() == pytest.approx(target.mean(), abs=0.001)


def test_rows_outside_the_fitting_part_reach_the_calibrator_but_not_the_booster(
    result: training.TrainingResult,
) -> None:
    _, calibration, evaluation = training._split(CUSTOMERS[LABEL], SETTINGS)
    changed = CUSTOMERS.copy()
    # The split depends on the labels only, so changed histories leave every row in its part.
    for part in (calibration, evaluation):
        changed.loc[part, "PAY_0"] = changed.loc[part, "PAY_0"].to_numpy()[::-1]

    other = training.train(changed, REGISTRY, SETTINGS)

    assert other.model.booster.model_to_string() == result.model.booster.model_to_string()
    assert other.model.calibrator != result.model.calibrator


def test_limits_for_extreme_values_come_from_the_fitting_part_alone(
    result: training.TrainingResult,
) -> None:
    fitting, calibration, evaluation = training._split(CUSTOMERS[LABEL], SETTINGS)

    def limits_after_changing(part: pd.Index) -> object:
        changed = CUSTOMERS.copy()
        changed.loc[part, "BILL_AMT1"] = 3 * changed.loc[part, "LIMIT_BAL"]
        return training.train(changed, REGISTRY, SETTINGS).model.limits

    assert limits_after_changing(calibration.union(evaluation)) == result.model.limits
    assert limits_after_changing(fitting[:300]) != result.model.limits


def test_an_extreme_value_scores_like_the_limit(result: training.TrainingResult) -> None:
    usual = CUSTOMERS[list(REGISTRY.allowed_columns)].head(1)
    highest = result.model.limits["limit_use"][1]
    at_once = [usual.assign(BILL_AMT1=usual["LIMIT_BAL"] * use) for use in (highest + 1, 15)]

    assert result.model.score(at_once[0]) == result.model.score(at_once[1])


def test_data_outside_the_registered_ranges_is_not_trained_on() -> None:
    customers = CUSTOMERS.assign(BILL_AMT1=CUSTOMERS["BILL_AMT1"].where(CUSTOMERS.index > 2, 10**8))

    with pytest.raises(ValueError, match=r"features: limit_use: must be from -10 to 20 \(3 rows\)"):
        training.train(customers, REGISTRY, SETTINGS)


def test_calibrated_probabilities_match_the_observed_rate(result: training.TrainingResult) -> None:
    unseen = generate_customers(rows=20_000, seed=1)
    probability = result.model.score(unseen[list(REGISTRY.allowed_columns)])

    assert ((probability > 0) & (probability < 1)).all()
    assert probability.mean() == pytest.approx(unseen[LABEL].mean(), abs=0.01)


def test_risk_never_moves_against_the_registered_direction(
    result: training.TrainingResult,
) -> None:
    late = {"months_late": 0.0, "months_late_before": 0.0}
    use = {"limit_use": 0.4, "limit_use_before": 0.4, "bill_change": 0.0}
    paid = {"paid_share": 0.3, "latest_paid_share": 0.3, "payment_to_limit": 0.1}
    base = {**late, **use, **paid}
    for feature in REGISTRY.features:
        if feature.monotone == 0:
            continue
        grid = pd.DataFrame([base] * 200)
        grid[feature.name] = np.linspace(*feature.valid_range, 200)  # type: ignore[call-overload]

        steps = np.diff(result.model.predict(grid[[f.name for f in REGISTRY.features]]))

        assert (steps * feature.monotone >= 0).all(), feature.name


def test_reference_stats_describe_every_feature(result: training.TrainingResult) -> None:
    stats = result.reference_stats

    assert list(stats) == [feature.name for feature in REGISTRY.features]
    assert stats["limit_use"]["p01"] < stats["limit_use"]["p99"]


def test_target_without_an_answer_is_refused() -> None:
    customers = CUSTOMERS.assign(**{LABEL: CUSTOMERS[LABEL].where(lambda label: label == 1)})

    with pytest.raises(ValueError, match=LABEL):
        training.train(customers, REGISTRY, SETTINGS)


def test_model_that_ranks_backwards_is_refused() -> None:
    # Calibration rows with the opposite labels
    customers = CUSTOMERS.copy()
    calibration = training._split(customers[LABEL], SETTINGS)[1]
    features = build_features(customers[list(REGISTRY.allowed_columns)], REGISTRY)
    booster = training.train(customers, REGISTRY, SETTINGS).model.booster

    with pytest.raises(ValueError, match="better than chance"):
        training._calibrate(
            booster, features.loc[calibration], 1 - customers[LABEL].loc[calibration]
        )


def test_shares_that_leave_no_training_rows_are_refused(tmp_path: Path) -> None:
    text = (CONFIGS / "model.yaml").read_text(encoding="utf-8")
    path = tmp_path / "model.yaml"
    path.write_text(text.replace("evaluation_share: 0.2", "evaluation_share: 0.8"))

    with pytest.raises(ConfigError, match="no rows for training"):
        load_model_settings(path)


def test_command_writes_a_bundle_with_its_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "customers.csv"
    write_customers(generate_customers(rows=2_000, seed=0), data)
    monkeypatch.chdir(ROOT)

    code, output = run("--data", data, "--out", tmp_path / "bundles")

    assert code == 0, output
    assert "roc_auc" in output
    [folder] = (tmp_path / "bundles").iterdir()
    manifest = load_bundle(folder).manifest
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)  # noqa: S607
    assert manifest.git_sha == head.stdout.strip()
    assert folder.name == f"{manifest.created_at:%Y-%m-%d}_{manifest.git_sha[:7]}"
    assert set(manifest.versions) == {"python", "lightgbm", "numpy", "pandas", "scikit-learn"}
    assert "SEX" not in (folder / "model.txt").read_text(encoding="utf-8")
    assert json.loads((folder / "metrics.json").read_bytes())["evaluation_rows"] == 400


def test_protected_columns_are_not_even_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "customers.csv"
    write_customers(generate_customers(rows=2_000, seed=0), data)
    seen: list[str] = []

    def spy(customers: pd.DataFrame, *_: object) -> None:
        seen.extend(customers.columns)
        raise ValueError("stop here")

    monkeypatch.setattr(training, "train", spy)
    monkeypatch.chdir(ROOT)

    code, _ = run("--data", data, "--out", tmp_path)

    assert code == 1
    assert set(seen) == {LABEL, *REGISTRY.allowed_columns}


def test_missing_data_file_gives_a_short_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)

    code, output = run("--data", tmp_path / "none.csv", "--out", tmp_path)

    assert code == 1
    assert "cannot be read" in output


def test_training_outside_a_clone_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "customers.csv"
    data.touch()
    shutil.copytree(CONFIGS, tmp_path / "configs")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)

    code, output = run("--data", data)

    assert code == 1
    assert "Git commit" in output
    assert not (tmp_path / "bundles").exists()
