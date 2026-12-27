"""Synthetic applications look like the real file, carry a signal and can be reproduced."""

import subprocess
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from glassbox.cli import app
from glassbox.config import load_feature_registry
from glassbox.data.synthetic import generate_applications
from glassbox.features import build_features

ROOT = Path(__file__).parents[2]
REGISTRY = load_feature_registry(ROOT / "configs/features.yaml")
APPLICATIONS = generate_applications(rows=20_000, seed=0)


def synth(*arguments: str | Path) -> tuple[int, str]:
    result = CliRunner().invoke(app, ["data", "synth", *map(str, arguments)])
    return result.exit_code, result.output


def test_columns_are_the_registered_ones_and_the_target() -> None:
    assert set(APPLICATIONS.columns) == {"TARGET", *REGISTRY.columns}


def test_about_eight_percent_have_payment_difficulties() -> None:
    assert set(APPLICATIONS["TARGET"]) == {0, 1}
    assert APPLICATIONS["TARGET"].mean() == pytest.approx(0.08, abs=0.01)


def test_known_quirks_are_present() -> None:
    employed = APPLICATIONS["DAYS_EMPLOYED"]

    assert (employed == 365_243).any()
    assert (employed[employed != 365_243] <= 0).all()
    assert (APPLICATIONS["DAYS_BIRTH"] < 0).all()
    assert APPLICATIONS["AMT_ANNUITY"].isna().any()
    assert APPLICATIONS["AMT_GOODS_PRICE"].isna().any()
    assert set(APPLICATIONS["CODE_GENDER"]) == {"F", "M", "XNA"}


def test_nobody_started_work_before_adulthood() -> None:
    employed = APPLICATIONS[APPLICATIONS["DAYS_EMPLOYED"] != 365_243]
    age_at_start = (employed["DAYS_EMPLOYED"] - employed["DAYS_BIRTH"]) / 365.25

    assert age_at_start.min() > 17.9


def test_risk_follows_each_ordered_feature_in_the_registered_direction() -> None:
    features = build_features(APPLICATIONS[list(REGISTRY.allowed_columns)], REGISTRY)

    for feature in REGISTRY.features:
        if feature.monotone == 0:
            continue
        values = features[feature.name]
        low = APPLICATIONS["TARGET"][values <= values.quantile(0.2)].mean()
        high = APPLICATIONS["TARGET"][values >= values.quantile(0.8)].mean()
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
    path = tmp_path / "new" / "applications.csv"

    code, output = synth("--rows", "50", "--out", path)

    assert code == 0, output
    assert "SYNTHETIC" in output
    pd.testing.assert_frame_equal(pd.read_csv(path), generate_applications(rows=50, seed=0))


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
    path = tmp_path / "applications.csv"

    code, _ = synth(*arguments, "--out", path)

    assert code == 2
    assert not path.exists()


def test_unwritable_output_gives_a_short_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.touch()

    code, output = synth("--rows", "5", "--out", blocker / "applications.csv")

    assert code == 1
    assert "cannot be written" in output
