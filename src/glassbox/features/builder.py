"""Turn raw columns into the registered features."""

from collections.abc import Callable, Iterable, Mapping

import numpy as np
import pandas as pd

from glassbox.config import Feature, FeatureRegistry
from glassbox.domain import Application

# The lowest and highest value of each feature that is winsorised
type Limits = Mapping[str, tuple[float, float]]

_LARGEST = float(np.finfo("float64").max)
# Which field of an application each raw column comes from
FIELD_OF_COLUMN = {
    "LIMIT_BAL": "current_limit",
    "PAY_0": "months_late",
    "PAY_2": "months_late_before",
    "BILL_AMT1": "latest_bill",
    "BILL_AMT2": "previous_bill",
    "BILL_AMT3": "earlier_bill",
    "PAY_AMT1": "latest_payment",
    "PAY_AMT2": "previous_payment",
}
ON_TIME = -1  # How the source data marks an account that is not behind


def _ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Divide. A result that would mean nothing is missing, and none is infinite."""
    return (numerator / denominator.where(denominator > 0)).clip(-_LARGEST, _LARGEST)


def _months_late(status: pd.Series) -> pd.Series:
    # -1 means paid on time. The source does not explain -2 and 0, and they are not delays either.
    # What sets them apart stays in the raw column.
    return status.clip(lower=0)


def _sum(raw: pd.DataFrame, *columns: str) -> pd.Series:
    """Add columns. If one is missing, so is the sum."""
    return raw[list(columns)].sum(axis="columns", skipna=False)


def _paid_share(paid: pd.Series, bills: pd.DataFrame) -> pd.Series:
    # A payment answers the bill of the month before. Paying more than the bill counts as all of
    # it, and a credit balance is not a bill. Without any bill, there is no share.
    due = bills.clip(lower=0)
    return _ratio(paid, _sum(due, *due.columns)).clip(upper=1)


# A formula receives only the columns its feature declares as source.
_FORMULAS: dict[str, Callable[[pd.DataFrame], pd.Series]] = {
    "months_late": lambda raw: _months_late(raw["PAY_0"]),
    "months_late_before": lambda raw: _months_late(raw["PAY_2"]),
    "limit_use": lambda raw: _ratio(raw["BILL_AMT1"], raw["LIMIT_BAL"]),
    "limit_use_before": lambda raw: _ratio(raw["BILL_AMT2"], raw["LIMIT_BAL"]),
    "bill_change": lambda raw: _ratio(raw["BILL_AMT1"] - raw["BILL_AMT3"], raw["LIMIT_BAL"]),
    "paid_share": lambda raw: _paid_share(
        _sum(raw, "PAY_AMT1", "PAY_AMT2"), raw[["BILL_AMT2", "BILL_AMT3"]]
    ),
    "latest_paid_share": lambda raw: _paid_share(raw["PAY_AMT1"], raw[["BILL_AMT2"]]),
    "payment_to_limit": lambda raw: _ratio(_sum(raw, "PAY_AMT1", "PAY_AMT2"), raw["LIMIT_BAL"]),
}


def build_features(
    raw: pd.DataFrame, registry: FeatureRegistry, limits: Limits | None = None
) -> pd.DataFrame:
    """Return the registered features, in the order of the registry, one row per input row.

    Pass allowed columns only: anything else raises an error, so that a protected or unknown
    column is noticed instead of dropped. A missing value gives a missing feature, and so does a
    division by zero.

    A model gets features built with the limits it was trained with. Without limits, extreme
    values stay visible, which is what learning the limits and checking the ranges need.
    """
    if refused := [str(name) for name in raw.columns if name not in registry.allowed_columns]:
        raise ValueError(f"raw columns not allowed by the registry: {', '.join(refused)}")
    if unknown := [f.name for f in registry.features if f.name not in _FORMULAS]:
        raise ValueError(f"features without a formula: {', '.join(unknown)}")
    needed = dict.fromkeys(column for f in registry.features for column in f.source)
    if absent := [column for column in needed if column not in raw.columns]:
        raise ValueError(f"raw columns missing from the input: {', '.join(absent)}")

    features = pd.DataFrame({f.name: _build(raw, f) for f in registry.features}, index=raw.index)
    return features if limits is None else winsorise(features, registry, limits)


def learn_limits(
    features: pd.DataFrame, registry: FeatureRegistry
) -> dict[str, tuple[float, float]]:
    """Find the limits for extreme values. Pass rows of the training split only."""
    limits = {}
    for name in registry.winsorised:
        low, high = features[name].quantile([0.005, 0.995])
        if np.isnan(low):
            raise ValueError(f"{name}: every training row is missing")
        limits[name] = (float(low), float(high))
    return limits


def winsorise(features: pd.DataFrame, registry: FeatureRegistry, limits: Limits) -> pd.DataFrame:
    """Cut each value beyond a limit back to that limit. Missing values stay missing."""
    if wrong := sorted(limits.keys() ^ set(registry.winsorised)):
        raise ValueError(f"limits and registry disagree about: {', '.join(wrong)}")
    return features.assign(**{name: features[name].clip(*limits[name]) for name in limits})


def _build(raw: pd.DataFrame, feature: Feature) -> pd.Series:
    source = raw[list(feature.source)]
    if feature.dtype == "category":
        values = _FORMULAS[feature.name](source)
        if not values.dropna().isin(feature.valid_range).all():
            raise ValueError(f"{feature.name}: the input has a value that is not in valid_range")
        # Listing the categories gives one row the same coding as a whole batch.
        return values.astype(pd.CategoricalDtype(list(feature.valid_range)))
    return _FORMULAS[feature.name](source.apply(_as_float))


def _as_float(column: pd.Series) -> pd.Series:
    try:
        return column.astype("float64")
    except (TypeError, ValueError):
        # Without the original error, which repeats the value
        raise ValueError(f"{column.name}: the input has a value that is not a number") from None


def to_raw_columns(applications: Iterable[Application]) -> pd.DataFrame:
    """Express applications in the columns of the training data, so both use one builder."""
    raw = pd.DataFrame(
        [
            {column: getattr(application, field) for column, field in FIELD_OF_COLUMN.items()}
            for application in applications
        ]
    )
    for column in ("PAY_0", "PAY_2"):
        raw[column] = raw[column].where(raw[column] > 0, ON_TIME)
    return raw
