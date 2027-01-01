"""Synthetic customers look like the real file, carry a signal and can be reproduced."""

import subprocess
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from glassbox.cli import app
from glassbox.config import load_feature_registry
from glassbox.data.columns import BILLS, ID, LABEL, NAMES, PAYMENTS, STATUS
from glassbox.data.raw import read_columns
from glassbox.data.synthetic import PLANTED_AGAINST, generate_customers
from glassbox.features import build_features

ROOT = Path(__file__).parents[2]
REGISTRY = load_feature_registry(ROOT / "configs/features.yaml")
CUSTOMERS = generate_customers(rows=20_000, seed=0)


def synth(*arguments: str | Path) -> tuple[int, str]:
    result = CliRunner().invoke(app, ["data", "synth", *map(str, arguments)])
    return result.exit_code, result.output


def test_columns_are_the_25_of_the_real_file() -> None:
    assert list(CUSTOMERS.columns) == list(NAMES.values())
    assert len(CUSTOMERS.columns) == 25


def test_about_22_percent_default() -> None:
    assert set(CUSTOMERS[LABEL]) == {0, 1}
    assert CUSTOMERS[LABEL].mean() == pytest.approx(0.22, abs=0.01)


def test_known_quirks_are_present() -> None:
    assert {0, 5, 6} < set(CUSTOMERS["EDUCATION"])
    assert 0 in set(CUSTOMERS["MARRIAGE"])
    assert {-2, -1, 0, 1, 2} < set(CUSTOMERS["PAY_0"])
    assert (CUSTOMERS[list(BILLS)] < 0).any(axis=None)
    assert (CUSTOMERS["BILL_AMT1"] > CUSTOMERS["LIMIT_BAL"]).any()
    assert CUSTOMERS.drop(columns=ID).duplicated().any()
    assert CUSTOMERS[ID].is_unique
    assert not CUSTOMERS.isna().any(axis=None)


def test_values_are_possible() -> None:
    assert (CUSTOMERS["LIMIT_BAL"] > 0).all()
    assert CUSTOMERS["AGE"].between(18, 100).all()
    assert (CUSTOMERS[list(PAYMENTS)] >= 0).all(axis=None)
    assert CUSTOMERS[list(STATUS)].isin(range(-2, 10)).all(axis=None)


def test_gender_and_age_say_nothing_about_the_outcome() -> None:
    by_gender = CUSTOMERS.groupby("SEX")[LABEL].mean()
    by_age = CUSTOMERS.groupby(CUSTOMERS["AGE"] < 30)[LABEL].mean()

    assert by_gender[1] == pytest.approx(by_gender[2], abs=0.02)
    assert by_age[True] == pytest.approx(by_age[False], abs=0.02)


def test_risk_follows_each_ordered_feature_in_the_registered_direction() -> None:
    features = build_features(CUSTOMERS[list(REGISTRY.allowed_columns)], REGISTRY)
    # An unused account pays nothing and is still safe, which says nothing about small payments.
    features = features[features["average_limit_use"] > 0]

    for feature in REGISTRY.features:
        if feature.monotone == 0:
            continue
        values = features[feature.name].dropna()
        # Most accounts are not late, so the lowest value alone can hold more than a fifth.
        low = CUSTOMERS[LABEL][values.index[values <= values.quantile(0.2)]].mean()
        high = CUSTOMERS[LABEL][values.index[values >= values.quantile(0.95)]].mean()
        assert (high - low) * feature.monotone > 0.03, feature.name


def test_same_seed_gives_an_identical_file_and_another_seed_does_not(tmp_path: Path) -> None:
    files = [tmp_path / name for name in ("a.csv", "b.csv", "c.csv")]
    for path, seed in zip(files, ("7", "7", "8"), strict=True):
        code, output = synth("--rows", "200", "--seed", seed, "--out", path)
        assert code == 0, output
    first, same, other = (path.read_bytes() for path in files)

    assert first == same
    assert first != other
    assert b"\r" not in first  # Windows must not write its own line endings


def test_command_creates_the_folder_and_says_the_data_is_synthetic(tmp_path: Path) -> None:
    path = tmp_path / "new" / "customers.csv"

    code, output = synth("--rows", "50", "--out", path)

    assert code == 0, output
    assert "SYNTHETIC" in output
    assert path.read_text().splitlines()[0].split(",") == list(NAMES)
    read = read_columns(path.read_bytes(), NAMES.values())
    pd.testing.assert_frame_equal(read, generate_customers(rows=50, seed=0))


def test_default_output_is_ignored_by_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    code, output = synth("--rows", "5")

    assert code == 0, output
    [written] = [path for path in tmp_path.rglob("*") if path.is_file()]
    relative = written.relative_to(tmp_path).as_posix()
    result = subprocess.run(["git", "check-ignore", "-q", relative], cwd=ROOT, check=False)  # noqa: S607
    assert result.returncode == 0, relative


@pytest.mark.parametrize("arguments", [("--rows", "0"), ("--seed", "-1")])
def test_impossible_option_is_refused(tmp_path: Path, arguments: tuple[str, str]) -> None:
    path = tmp_path / "customers.csv"

    code, _ = synth(*arguments, "--out", path)

    assert code == 2
    assert not path.exists()


def test_unwritable_output_gives_a_short_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.touch()

    code, output = synth("--rows", "5", "--out", blocker / "customers.csv")

    assert code == 1
    assert "cannot be written" in output


# A disparity on purpose, for the test of the fairness gate


def test_a_planted_bias_changes_only_histories_of_one_group_that_repaid() -> None:
    fair, biased = generate_customers(5_000, 0), generate_customers(5_000, 0, 0.5)

    pd.testing.assert_frame_equal(biased, generate_customers(5_000, 0, 0.5))
    history = [*STATUS, *BILLS, *PAYMENTS, "LIMIT_BAL"]
    others = [name for name in fair.columns if name not in history]
    pd.testing.assert_frame_equal(fair[others], biased[others])
    changed = (fair[history] != biased[history]).any(axis=1)
    assert 0.4 < changed[(fair["SEX"] == PLANTED_AGAINST) & (fair[LABEL] == 0)].mean() < 0.6
    assert set(fair.loc[changed, "SEX"]) == {PLANTED_AGAINST}
    assert set(fair.loc[changed, LABEL]) == {0}


def test_without_strength_nothing_is_planted() -> None:
    pd.testing.assert_frame_equal(generate_customers(2_000, 3), generate_customers(2_000, 3, 0))


@pytest.mark.parametrize("strength", [-0.1, 1.1, float("nan")])
def test_an_impossible_strength_is_refused(strength: float) -> None:
    with pytest.raises(ValueError, match="from 0 to 1"):
        generate_customers(100, 0, strength)


def test_a_file_with_planted_bias_is_labelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    options = ("--rows", "500", "--bias-strength", "0.4")

    code, output = synth(*options)
    refused, reason = synth(*options, "--out", "customers.csv")

    assert code == 0, output
    assert "PLANTED BIAS" in output
    assert (refused, "must contain planted_bias" in reason) == (1, True)
    assert [path.parent.name for path in tmp_path.rglob("*.csv")] == ["planted_bias"]
