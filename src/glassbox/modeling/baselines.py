"""The first two steps of the ladder: spec section 6.1."""

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from glassbox.modeling.dataset import Dataset
from glassbox.modeling.metrics import Floats

CONSTANT = "constant"
LOGISTIC = "logistic_regression"


def predict_baselines(data: Dataset, part: str) -> tuple[dict[str, Floats], dict[str, float]]:
    """Fit both on `train`. Return their probabilities for one split, and the coefficients.

    The coefficients belong to standardised features, so their sizes can be compared.
    """
    features, target = data.rows("train")
    wanted, _ = data.rows(part)
    # A missing share means that there was no bill. The indicator lets the model use that.
    logistic = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True),
        StandardScaler(),
        LogisticRegression(max_iter=1_000),
    )
    logistic.fit(features, target)
    names = logistic[0].get_feature_names_out(features.columns)
    coefficients = pd.Series(logistic[-1].coef_[0], index=names)
    return {
        CONSTANT: np.full(len(wanted), float(target.mean())),
        LOGISTIC: np.asarray(logistic.predict_proba(wanted)[:, 1], dtype="float64"),
    }, {str(name): float(value) for name, value in coefficients.items()}
