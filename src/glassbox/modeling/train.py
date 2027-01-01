"""Model fitting. Must never reach `glassbox.data.audit_vault`."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from glassbox.config import ModelSettings
from glassbox.modeling.bundle import Calibrator, CreditModel
from glassbox.modeling.dataset import Dataset
from glassbox.modeling.reference import TrainingReference, describe_training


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
    reference: TrainingReference


def train(data: Dataset, settings: ModelSettings) -> TrainingResult:
    """Fit on `train`, tune on `valid` and calibrate on `calib`."""
    directions = [feature.monotone for feature in data.registry.features]
    tuned = search(data.rows("train"), data.rows("valid"), directions, settings)
    model = CreditModel(
        tuned.booster, calibrate(tuned.booster, *data.rows("calib")), data.registry, data.limits
    )
    reference = describe_training(data.unlimited.loc[data.parts["train"]], data.registry)
    return TrainingResult(model, tuned, reference)


def search(
    fitting: tuple[pd.DataFrame, pd.Series],
    checking: tuple[pd.DataFrame, pd.Series],
    directions: Sequence[int],
    settings: ModelSettings,
    weights: pd.Series | None = None,
) -> Tuned:
    """Try random combinations of the settings and keep the one with the lowest log loss.

    There are no class weights and no resampling: both distort the probabilities that the policy
    acts on. `weights` exists for the study of ways to reduce unfairness, and nothing else.
    """
    choices = settings.search.model_dump(exclude={"trials"})
    rng = np.random.default_rng(settings.seed)
    best: Tuned | None = None
    for _ in range(settings.search.trials):
        parameters = {name: rng.choice(values).item() for name, values in choices.items()}
        data = lgb.Dataset(*fitting, weight=weights)
        booster = lgb.train(
            _parameters(directions, settings, parameters),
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


def fit_once(
    data: lgb.Dataset,
    tuned: Mapping[str, float],
    directions: Sequence[int],
    settings: ModelSettings,
) -> lgb.Booster:
    """Train with settings that a search has already found."""
    parameters = {name: value for name, value in tuned.items() if name != "rounds"}
    return lgb.train(
        _parameters(directions, settings, parameters), data, num_boost_round=int(tuned["rounds"])
    )


def _parameters(
    directions: Sequence[int], settings: ModelSettings, tuned: Mapping[str, float]
) -> dict[str, Any]:
    return {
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
        **tuned,
    }


def calibrate(booster: lgb.Booster, features: pd.DataFrame, target: pd.Series) -> Calibrator:
    """Platt scaling (ADR-006) on the log-odds, where a perfect model needs no correction."""
    log_odds = np.asarray(booster.predict(features, raw_score=True)).reshape(-1, 1)
    fit = LogisticRegression(alpha=0).fit(log_odds, target)  # Two coefficients, no penalty
    slope, intercept = float(fit.coef_[0, 0]), float(fit.intercept_[0])
    if slope <= 0:
        raise ValueError("the model does not rank the calibration rows better than chance")
    return Calibrator(slope=slope, intercept=intercept)
