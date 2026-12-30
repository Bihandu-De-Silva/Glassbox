"""Check built features against the registry: spec section 5.6."""

import pandas as pd
import pandera.pandas as pa

from glassbox.config import Feature, FeatureRegistry
from glassbox.validation import check_table


def check_features(features: pd.DataFrame, registry: FeatureRegistry, place: str) -> None:
    """Raise an error that names each feature, its rule and the number of rows that break it."""
    columns = {feature.name: _column(feature) for feature in registry.features}
    check_table(features, pa.DataFrameSchema(columns, strict=True, ordered=True), place)


def _column(feature: Feature) -> pa.Column:
    if feature.dtype == "category":
        return pa.Column(pd.CategoricalDtype(list(feature.valid_range)), nullable=True)
    low, high = (float(limit) for limit in feature.valid_range)
    rule = pa.Check.in_range(low, high, error=f"must be from {low:g} to {high:g}")
    return pa.Column("float64", rule, nullable=True)
