"""Turn raw columns into the registered features."""

from collections.abc import Callable, Iterable

import numpy as np
import pandas as pd

from glassbox.config import Feature, FeatureRegistry
from glassbox.domain import Application, ContractType

DAYS_PER_YEAR = 365.25
MISSING_TEXT = ["XNA", "XAP"]  # How the source data writes a missing category
RAW_CONTRACT_TYPE = {
    ContractType.CASH: "Cash loans",
    ContractType.REVOLVING: "Revolving loans",
}
# Which field of an application each raw column comes from
FIELD_OF_COLUMN = {
    "AMT_INCOME_TOTAL": "income",
    "AMT_CREDIT": "requested_amount",
    "AMT_ANNUITY": "annuity",
    "AMT_GOODS_PRICE": "goods_price",
    "DAYS_EMPLOYED": "years_employed",
    "NAME_CONTRACT_TYPE": "contract_type",
}


def _ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Divide, and give a missing value where the result would mean nothing."""
    ratio = numerator / denominator.where(denominator > 0)
    return ratio.where(np.isfinite(ratio))


def _years_employed(raw: pd.DataFrame) -> pd.Series:
    # Days count backwards from the application, so they are never positive. The marker for "no
    # employment record", 365243, is.
    days = raw["DAYS_EMPLOYED"]
    return days.where(days <= 0).abs() / DAYS_PER_YEAR


# A formula receives only the columns its feature declares as source.
_FORMULAS: dict[str, Callable[[pd.DataFrame], pd.Series]] = {
    "credit_to_income": lambda raw: _ratio(raw["AMT_CREDIT"], raw["AMT_INCOME_TOTAL"]),
    "annuity_to_income": lambda raw: _ratio(raw["AMT_ANNUITY"], raw["AMT_INCOME_TOTAL"]),
    "credit_to_goods_price": lambda raw: _ratio(raw["AMT_CREDIT"], raw["AMT_GOODS_PRICE"]),
    "years_employed": _years_employed,
    "contract_type": lambda raw: raw["NAME_CONTRACT_TYPE"],
}


def build_features(raw: pd.DataFrame, registry: FeatureRegistry) -> pd.DataFrame:
    """Return the registered features, in the order of the registry, one row per input row.

    Pass allowed columns only: anything else raises an error, so that a protected or unknown
    column is noticed instead of dropped. A missing value gives a missing feature.
    """
    if refused := [str(name) for name in raw.columns if name not in registry.allowed_columns]:
        raise ValueError(f"raw columns not allowed by the registry: {', '.join(refused)}")
    if unknown := [f.name for f in registry.features if f.name not in _FORMULAS]:
        raise ValueError(f"features without a formula: {', '.join(unknown)}")
    needed = dict.fromkeys(column for f in registry.features for column in f.source)
    if absent := [column for column in needed if column not in raw.columns]:
        raise ValueError(f"raw columns missing from the input: {', '.join(absent)}")

    return pd.DataFrame({f.name: _build(raw, f) for f in registry.features}, index=raw.index)


def _build(raw: pd.DataFrame, feature: Feature) -> pd.Series:
    source = raw[list(feature.source)]
    if feature.dtype == "category":
        values = _FORMULAS[feature.name](source)
        values = values.mask(values.isin(MISSING_TEXT))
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
    return pd.DataFrame(
        [
            {
                "AMT_INCOME_TOTAL": application.income,
                "AMT_CREDIT": application.requested_amount,
                "AMT_ANNUITY": application.annuity,
                "AMT_GOODS_PRICE": application.goods_price,
                "DAYS_EMPLOYED": None
                if application.years_employed is None
                else -application.years_employed * DAYS_PER_YEAR,
                "NAME_CONTRACT_TYPE": RAW_CONTRACT_TYPE[application.contract_type],
            }
            for application in applications
        ]
    )
