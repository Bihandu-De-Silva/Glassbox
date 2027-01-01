"""Turn raw columns into the registered features."""

from collections.abc import Callable, Iterable, Mapping

import numpy as np
import numpy.typing as npt
import pandas as pd

from glassbox.config import Feature, FeatureRegistry
from glassbox.domain import AccountHistory

# The lowest and highest value of each feature that is winsorised
type Limits = Mapping[str, tuple[float, float]]
type Floats = npt.NDArray[np.float64]

_LARGEST = float(np.finfo("float64").max)
# The columns of the training data, from the latest month back
_STATUS = ("PAY_0", "PAY_2", "PAY_3", "PAY_4", "PAY_5", "PAY_6")
_BILLS = tuple(f"BILL_AMT{month}" for month in range(1, 7))
_PAYMENTS = tuple(f"PAY_AMT{month}" for month in range(1, 7))
ON_TIME = -1  # How the source data marks an account that is not behind


def _ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Divide. A result that would mean nothing is missing, and none is infinite."""
    return (numerator / denominator.where(denominator > 0)).clip(-_LARGEST, _LARGEST)


def _months_late[Table: (pd.Series, pd.DataFrame)](status: Table) -> Table:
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


def _count(conditions: pd.DataFrame, known: pd.DataFrame) -> pd.Series:
    """Count the months in which something is true. If one month is unknown, so is the count."""
    count = conditions.sum(axis="columns").astype("float64")
    return count.where(known.notna().all(axis="columns"))


def _months_without_payment(raw: pd.DataFrame) -> pd.Series:
    # The bill of the latest month is not due yet, and the payment for the oldest one is known.
    due, paid = raw[list(_BILLS[1:])], raw[list(_PAYMENTS[:-1])]
    nothing_paid = pd.DataFrame(
        {
            bill: (due[bill] > 0) & (paid[payment] == 0)
            for bill, payment in zip(due, paid, strict=True)
        }
    )
    return _count(nothing_paid, raw[[*due.columns, *paid.columns]])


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
    "worst_delay": lambda raw: _months_late(raw).max(axis="columns", skipna=False),
    "months_with_delay": lambda raw: _count(raw > 0, raw),
    "average_limit_use": lambda raw: _ratio(_sum(raw, *_BILLS), 6 * raw["LIMIT_BAL"]),
    "bill_change_six_months": lambda raw: _ratio(
        raw["BILL_AMT1"] - raw["BILL_AMT6"], raw["LIMIT_BAL"]
    ),
    "paid_share_six_months": lambda raw: _paid_share(
        _sum(raw, *_PAYMENTS[:-1]), raw[list(_BILLS[1:])]
    ),
    "payment_to_limit_six_months": lambda raw: _ratio(_sum(raw, *_PAYMENTS), raw["LIMIT_BAL"]),
    "months_without_payment": _months_without_payment,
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

    # Converted once, because most columns belong to several features
    categories = {column for f in registry.features if f.dtype == "category" for column in f.source}
    source = pd.DataFrame(
        {name: raw[name] if name in categories else _as_float(raw[name]) for name in needed},
        index=raw.index,
    )
    features = pd.DataFrame({f.name: _build(source, f) for f in registry.features}, index=raw.index)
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


def _build(columns: pd.DataFrame, feature: Feature) -> pd.Series:
    source = columns[list(feature.source)]
    if feature.dtype == "category":
        values = _FORMULAS[feature.name](source)
        if not values.dropna().isin(feature.valid_range).all():
            raise ValueError(f"{feature.name}: the input has a value that is not in valid_range")
        # Listing the categories gives one row the same coding as a whole batch.
        return values.astype(pd.CategoricalDtype(list(feature.valid_range)))
    return _FORMULAS[feature.name](source)


def _as_float(column: pd.Series) -> pd.Series:
    try:
        return column.astype("float64")
    except (TypeError, ValueError):
        # Without the original error, which repeats the value
        raise ValueError(f"{column.name}: the input has a value that is not a number") from None


def to_raw_columns(histories: Iterable[AccountHistory]) -> pd.DataFrame:
    """Express accounts in the columns of the training data, so both use one builder."""
    rows = []
    for history in histories:
        row = {"LIMIT_BAL": history.current_limit}
        for month, status, bill, payment in zip(
            history.months, _STATUS, _BILLS, _PAYMENTS, strict=True
        ):
            row[status] = month.months_late if month.months_late > 0 else ON_TIME
            row[bill] = month.bill
            row[payment] = month.payment
        rows.append(row)
    return pd.DataFrame(rows)


def read_latest(raw: pd.DataFrame) -> tuple[float, float, float, float]:
    """Return the latest payment, the latest bill, the bill before it, and the months behind."""
    if len(raw) != 1:
        raise ValueError("this reads one account at a time")
    row = raw.iloc[0]
    status = max(float(row[_STATUS[0]]), 0.0)
    return float(row[_PAYMENTS[0]]), float(row[_BILLS[0]]), float(row[_BILLS[1]]), status


def with_other_latest_month(
    raw: pd.DataFrame, payments: Floats, months_late: Floats
) -> pd.DataFrame:
    """Repeat one account with other latest payments and other months behind, one row for each.

    Money that is paid is no longer owed, so a larger payment lowers the latest bill by as much.
    The features are not touched here. The builder computes them from the changed columns.
    """
    payment, bill, _, _ = read_latest(raw)
    changed = raw.loc[raw.index.repeat(len(payments))].reset_index(drop=True)
    changed[_PAYMENTS[0]] = payments
    changed[_BILLS[0]] = bill - (payments - payment)
    status = pd.Series(months_late).where(months_late > 0, ON_TIME)
    # Whoever is not behind keeps the code of the source, which has several for that.
    now = float(raw[_STATUS[0]].iloc[0])
    changed[_STATUS[0]] = status.where(months_late != max(now, 0), now)
    return changed
