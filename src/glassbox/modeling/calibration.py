"""Compare ways to turn the output of the model into probabilities: ADR-006."""

from dataclasses import dataclass
from typing import Any, Self

import lightgbm as lgb
import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator

from glassbox.modeling.bundle import CreditModel
from glassbox.modeling.dataset import Dataset
from glassbox.modeling.metrics import (
    Economics,
    Estimate,
    Floats,
    calibration_error_by_chance,
    measure,
)

CHOSEN = "sigmoid on log-odds"
REPORTED = ("roc_auc", "brier_score", "log_loss", "calibration_error")


@dataclass(frozen=True)
class Method:
    """How good the probabilities of one method are, and how many different ones it gives."""

    metrics: dict[str, Estimate]
    error_by_chance: float
    distinct_scores: int


class _Fitted(ClassifierMixin, BaseEstimator):
    """The trained model in the form that scikit-learn expects of a classifier."""

    def __init__(self, booster: lgb.Booster | None = None) -> None:
        self.booster = booster
        self.classes_ = np.array([0, 1])

    def fit(self, *_: object) -> Self:
        raise NotImplementedError("the model is trained already")

    def predict_proba(self, features: pd.DataFrame) -> Floats:
        assert self.booster is not None  # noqa: S101 - scikit-learn asks for a default only
        probability = np.asarray(self.booster.predict(features), dtype="float64")
        return np.column_stack([1 - probability, probability])

    def predict(self, features: pd.DataFrame) -> npt.NDArray[np.bool_]:
        """scikit-learn refuses a classifier without this, but does not call it."""
        return self.predict_proba(features)[:, 1] >= 0.5


def compare_methods(
    model: CreditModel, data: Dataset, part: str, economics: Economics, *, seed: int
) -> dict[str, Method]:
    """Fit every method on `calib` and measure all of them on the same other rows."""
    features, target = data.rows(part)
    fitted = _Fitted(model.booster)
    probabilities: dict[str, Any] = {
        "none": fitted.predict_proba(features)[:, 1],
        CHOSEN: model.predict(features),
    }
    for name, method in (("sigmoid on probabilities", "sigmoid"), ("isotonic", "isotonic")):
        calibrated = CalibratedClassifierCV(FrozenEstimator(fitted), method=method)
        calibrated.fit(*data.rows("calib"))
        probabilities[name] = calibrated.predict_proba(features)[:, 1]
    methods = {}
    for name, probability in probabilities.items():
        metrics = measure(target, probability, economics, seed=seed)
        methods[name] = Method(
            metrics={metric: metrics[metric] for metric in REPORTED},
            error_by_chance=calibration_error_by_chance(probability, seed=seed),
            distinct_scores=len(np.unique(probability)),
        )
    return methods
