"""Find values outside the ranges the model was validated on."""

from dataclasses import dataclass

import pandas as pd

from glassbox.config import FeatureRegistry
from glassbox.features.builder import FIELD_OF_COLUMN, build_features


@dataclass(frozen=True)
class OutOfRange:
    """A feature outside its range, and the fields of the application it was computed from."""

    feature: str
    fields: tuple[str, ...]
    lowest: float
    highest: float


def find_out_of_range(raw: pd.DataFrame, registry: FeatureRegistry) -> list[OutOfRange]:
    """Check the columns made by `to_raw_columns`. A value that was not stated is allowed."""
    built = build_features(raw, registry)
    problems = []
    for feature in registry.features:
        if feature.dtype == "category":
            continue  # The builder refuses a category it does not know.
        low, high = (float(limit) for limit in feature.valid_range)
        stated = raw[list(feature.source)].notna().all(axis="columns")
        # A ratio too large for a number is missing although its parts were stated. It fails too.
        if (stated & ~built[feature.name].between(low, high)).any():
            fields = tuple(FIELD_OF_COLUMN[column] for column in feature.source)
            problems.append(OutOfRange(feature.name, fields, low, high))
    return problems
