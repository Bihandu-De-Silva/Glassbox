"""Model fitting. Must never reach `glassbox.data.audit_vault`."""

import hashlib
import platform
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.model_selection import train_test_split

from glassbox.config import (
    FeatureRegistry,
    ModelSettings,
    PolicySettings,
    parse_yaml,
)
from glassbox.features import build_features
from glassbox.modeling.bundle import Calibrator, CreditModel, Provenance, write_bundle

TARGET = "TARGET"
PACKAGES = ("lightgbm", "numpy", "pandas", "scikit-learn")


@dataclass(frozen=True)
class TrainingResult:
    model: CreditModel
    metrics: dict[str, float]
    reference_stats: dict[str, Any]


def train_bundle(
    *, data: Path, settings: ModelSettings, registry_file: Path, policy_file: Path, out: Path
) -> tuple[Path, dict[str, float]]:
    """Train on a CSV file and write a bundle. Return its folder and the metrics."""
    # Each file is read once, so the bundle describes exactly what was used.
    registry_yaml, policy_yaml = registry_file.read_bytes(), policy_file.read_bytes()
    registry = parse_yaml(registry_yaml, FeatureRegistry, str(registry_file))
    parse_yaml(policy_yaml, PolicySettings, str(policy_file))
    content = data.read_bytes()
    git_sha, uncommitted_changes = _git_state()

    # Only these columns are read, so gender and age never enter this process.
    applications = pd.read_csv(BytesIO(content), usecols=[TARGET, *registry.allowed_columns])
    result = train(applications, registry, settings)
    folder = write_bundle(
        out,
        model=result.model,
        registry_yaml=registry_yaml,
        policy_yaml=policy_yaml,
        metrics=result.metrics,
        reference_stats=result.reference_stats,
        provenance=Provenance(
            created_at=datetime.now(UTC),
            git_sha=git_sha,
            uncommitted_changes=uncommitted_changes,
            data_sha256=hashlib.sha256(content).hexdigest(),
            versions={
                "python": platform.python_version(),
                **{package: version(package) for package in PACKAGES},
            },
        ),
    )
    return folder, result.metrics


def train(
    applications: pd.DataFrame, registry: FeatureRegistry, settings: ModelSettings
) -> TrainingResult:
    """Fit on one part of the rows, calibrate on a second and measure on a third."""
    target = applications[TARGET]
    if not target.isin([0, 1]).all():
        raise ValueError(f"{TARGET}: every row needs 0 or 1")
    fitting, calibration, evaluation = _split(target, settings)
    features = build_features(applications[list(registry.allowed_columns)], registry)

    booster = lgb.train(
        {
            "objective": "binary",
            "learning_rate": settings.learning_rate,
            "num_leaves": settings.num_leaves,
            "min_data_in_leaf": settings.min_data_in_leaf,
            "monotone_constraints": [feature.monotone for feature in registry.features],
            "seed": settings.seed,
            # Sums over several threads can differ in the last digits from run to run.
            "deterministic": True,
            "force_row_wise": True,
            "num_threads": 1,
            "verbosity": -1,
        },
        lgb.Dataset(features.loc[fitting], target.loc[fitting]),
        num_boost_round=settings.rounds,
    )
    model = CreditModel(
        booster,
        _calibrate(booster, features.loc[calibration], target.loc[calibration]),
        registry,
    )
    return TrainingResult(
        model,
        _measure(target.loc[evaluation], model.predict(features.loc[evaluation])),
        _reference_stats(features.loc[fitting], registry),
    )


def _split(target: pd.Series, settings: ModelSettings) -> tuple[pd.Index, pd.Index, pd.Index]:
    """Divide the rows at random, with the same share of payment difficulties in each part."""
    held_out = settings.calibration_share + settings.evaluation_share
    fitting, rest = train_test_split(
        target, test_size=held_out, stratify=target, random_state=settings.seed
    )
    calibration, evaluation = train_test_split(
        rest,
        test_size=settings.evaluation_share / held_out,
        stratify=rest,
        random_state=settings.seed,
    )
    return fitting.index, calibration.index, evaluation.index


def _calibrate(booster: lgb.Booster, features: pd.DataFrame, target: pd.Series) -> Calibrator:
    """Platt scaling (ADR-006) on the log-odds, where a perfect model needs no correction."""
    log_odds = np.asarray(booster.predict(features, raw_score=True)).reshape(-1, 1)
    fit = LogisticRegression(alpha=0).fit(log_odds, target)  # Two coefficients, no penalty
    slope, intercept = float(fit.coef_[0, 0]), float(fit.intercept_[0])
    if slope <= 0:
        raise ValueError("the model does not rank the calibration rows better than chance")
    return Calibrator(slope=slope, intercept=intercept)


def _measure(target: pd.Series, probability: npt.NDArray[np.float64]) -> dict[str, float]:
    """Compare with the best constant prediction, which is the floor for any model."""
    constant = np.full(len(target), target.mean())
    return {
        "evaluation_rows": len(target),
        "base_rate": float(target.mean()),
        "roc_auc": float(roc_auc_score(target, probability)),
        "brier_score": float(brier_score_loss(target, probability)),
        "brier_score_constant": float(brier_score_loss(target, constant)),
        "log_loss": float(log_loss(target, probability)),
        "log_loss_constant": float(log_loss(target, constant)),
    }


def _reference_stats(features: pd.DataFrame, registry: FeatureRegistry) -> dict[str, Any]:
    """Describe the training rows. Quantiles, because an extreme value belongs to one person."""
    stats: dict[str, Any] = {}
    for feature in registry.features:
        values = features[feature.name].dropna()
        if values.empty:
            raise ValueError(f"{feature.name}: every training row is missing")
        if feature.dtype == "category":
            shares = values.value_counts(normalize=True)
            stats[feature.name] = {"shares": {str(k): float(v) for k, v in shares.items()}}
        else:
            stats[feature.name] = {
                "p01": float(values.quantile(0.01)),
                "p99": float(values.quantile(0.99)),
            }
    return stats


def _git_state() -> tuple[str, bool]:
    """Return the current commit, and whether the working copy differs from it."""
    return _git("rev-parse", "HEAD").strip(), bool(_git("status", "--porcelain"))


def _git(*arguments: str) -> str:
    try:
        result = subprocess.run(  # noqa: S603
            ["git", *arguments],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        raise ValueError(
            "a bundle records its Git commit, so train inside a clone with Git installed"
        ) from None
    return result.stdout
