"""Recognise applications that are unlike the training data: spec sections 4.5 and 7.1.

The rule in one sentence: a case is unusual when one of its features lies beyond what about one in
a thousand training customers had in that direction, or belongs to a group that is new.
"""

from typing import Annotated, Self

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from glassbox.config import FeatureRegistry
from glassbox.domain import ScoreFlag

RARE = 0.001
# Fewer customers than this never decide a number in the file, so nobody can be recognised in it.
FEWEST_CUSTOMERS = 10
# An account without a bill lacks 3 of the 15 features, which is normal. More than this is not.
MOST_MISSING = 0.25

type Flags = frozenset[ScoreFlag]


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class UsualRange(_Entry):
    low: float
    high: float

    @model_validator(mode="after")
    def _low_first(self) -> Self:
        if self.low > self.high:
            raise ValueError("low must not be above high")
        return self


class UsualGroups(_Entry):
    shares: dict[str, Annotated[float, Field(gt=0, le=1)]]


class TrainingReference(_Entry):
    """What is usual for each feature. Aggregates of the training rows only."""

    rows: int = Field(ge=1)
    most_missing: float = Field(ge=0, le=1)
    features: dict[str, UsualRange | UsualGroups]


def describe_training(features: pd.DataFrame, registry: FeatureRegistry) -> TrainingReference:
    """Describe the training rows, before extreme values are cut."""
    usual: dict[str, UsualRange | UsualGroups] = {}
    for feature in registry.features:
        values = features[feature.name].dropna()
        if len(values) < 2 * FEWEST_CUSTOMERS:
            raise ValueError(f"{feature.name}: too few training rows have a value")
        if feature.dtype == "category":
            counts = values.value_counts()
            kept = counts[counts >= FEWEST_CUSTOMERS]
            usual[feature.name] = UsualGroups(
                shares={str(group): float(count / len(values)) for group, count in kept.items()}
            )
        else:
            rare = max(RARE, FEWEST_CUSTOMERS / len(values))
            low, high = values.quantile([rare, 1 - rare])
            usual[feature.name] = UsualRange(low=float(low), high=float(high))
    return TrainingReference(rows=len(features), most_missing=MOST_MISSING, features=usual)


def flag_unusual(features: pd.DataFrame, reference: TrainingReference) -> list[Flags]:
    """Return the flags of each row. The features must be those before extreme values are cut."""
    unusual = np.zeros(len(features), dtype=bool)
    for name, usual in reference.features.items():
        values = features[name]
        if isinstance(usual, UsualGroups):
            strange = ~values.astype("string").isin(list(usual.shares))
        else:
            strange = (values < usual.low) | (values > usual.high)
        unusual |= (strange & values.notna()).to_numpy(dtype=bool)
    incomplete = features[list(reference.features)].isna().mean(axis=1) > reference.most_missing
    return [
        frozenset(
            ([ScoreFlag.OUT_OF_DISTRIBUTION] if strange else [])
            + ([ScoreFlag.DATA_QUALITY] if lacking else [])
        )
        for strange, lacking in zip(unusual, incomplete, strict=True)
    ]
