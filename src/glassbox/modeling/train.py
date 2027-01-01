"""Model fitting. Must never reach `glassbox.data.audit_vault`."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from glassbox.config import FeatureRegistry, ModelSettings
from glassbox.modeling.bundle import Calibrator, CreditModel
from glassbox.modeling.dataset import Dataset


@dataclass(frozen=True)
class Tuned:
    """The best model of a random search."""

    booster: lgb.Booster
    parameters: Mapping[str, float]
    valid_log_loss: float


@dataclass(frozen=True)
class TrainingResult:
    model: CreditModel
    tuned: Tuned
    reference_stats: dict[str, Any]


def train(data: Dataset, settings: ModelSettings) -> TrainingResult:
    """Fit on `train`, tune on `valid` and calibrate on `calib`."""
    directions = [feature.monotone for feature in data.registry.features]
    tuned = search(data.rows("train"), data.rows("valid"), directions, settings)
    model = CreditModel(
        tuned.booster, _calibrate(tuned.booster, *data.rows("calib")), data.registry, data.limits
    )
    stats = _reference_stats(data.unlimited.loc[data.parts["train"]], data.registry)
    return TrainingResult(model, tuned, stats)


def search(
    fitting: tuple[pd.DataFrame, pd.Series],
    checking: tuple[pd.DataFrame, pd.Series],
    directions: Sequence[int],
    settings: ModelSettings,
) -> Tuned:
    """Try random combinations of the settings and keep the one with the lowest log loss.

    There are no class weights and no resampling: both distort the probabilities that the policy
    acts on.
    """
    choices = settings.search.model_dump(exclude={"trials"})
    rng = np.random.default_rng(settings.seed)
    best: Tuned | None = None
    for _ in range(settings.search.trials):
        parameters = {name: rng.choice(values).item() for name, values in choices.items()}
        data = lgb.Dataset(*fitting)
        booster = lgb.train(
            {
                "objective": "binary",
                "metric": "binary_logloss",
                "learning_rate": settings.learning_rate,
                "monotone_constraints": list(directions),
                "seed": settings.seed,
                # Sums over several threads can differ in the last digits from run to run.
                "deterministic": True,
                "force_row_wise": True,
                "num_threads": 1,
                "verbosity": -1,
                **parameters,
            },
            data,
            num_boost_round=settings.max_rounds,
            valid_sets=[data.create_valid(*checking)],
            valid_names=["valid"],
            callbacks=[lgb.early_stopping(settings.early_stopping_rounds, verbose=False)],
        )
        loss = float(booster.best_score["valid"]["binary_logloss"])
        if best is None or loss < best.valid_log_loss:
            best = Tuned(booster, {**parameters, "rounds": booster.best_iteration}, loss)
    assert best is not None  # noqa: S101 - there is at least one trial
    # Without the trees after the best one, so that the file holds exactly the chosen model
    chosen = lgb.Booster(
        model_str=best.booster.model_to_string(num_iteration=best.booster.best_iteration)
    )
    return Tuned(chosen, best.parameters, best.valid_log_loss)


def _calibrate(booster: lgb.Booster, features: pd.DataFrame, target: pd.Series) -> Calibrator:
    """Platt scaling (ADR-006) on the log-odds, where a perfect model needs no correction."""
    log_odds = np.asarray(booster.predict(features, raw_score=True)).reshape(-1, 1)
    fit = LogisticRegression(alpha=0).fit(log_odds, target)  # Two coefficients, no penalty
    slope, intercept = float(fit.coef_[0, 0]), float(fit.intercept_[0])
    if slope <= 0:
        raise ValueError("the model does not rank the calibration rows better than chance")
    return Calibrator(slope=slope, intercept=intercept)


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
