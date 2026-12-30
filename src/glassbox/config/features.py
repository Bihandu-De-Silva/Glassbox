"""The feature registry, read from `features.yaml`: which raw columns the model may use, and how."""

from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from glassbox.config.files import load_yaml

Text = Annotated[str, Field(min_length=1)]


class ColumnStatus(StrEnum):
    ALLOWED = "allowed"
    AUDIT_ONLY = "audit_only"
    DENIED = "denied"


class ReasonGroup(StrEnum):
    """Features that are explained to an applicant together, with one text per group."""

    CREDIT_USE = "credit_use"
    PAYMENT_AMOUNT = "payment_amount"
    REPAYMENT_HISTORY = "repayment_history"


class Actionability(StrEnum):
    """Whether a counterfactual may move the feature. None is moved directly."""

    DERIVED = "derived"  # Moves only when its raw inputs move
    FIXED = "fixed"


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class RawColumn(_Entry):
    status: ColumnStatus
    rationale: Text


class Feature(_Entry):
    name: Text
    source: tuple[Text, ...] = Field(min_length=1)
    dtype: Literal["float", "category"]
    # Lowest and highest value of a float, or every value of a category
    valid_range: tuple[float, float] | tuple[Text, ...]
    winsorise: bool = False  # Whether extreme values are cut to limits learned in training
    monotone: Literal[-1, 0, 1]
    reason_group: ReasonGroup
    actionable: Actionability
    rationale: Text

    @model_validator(mode="after")
    def _range_fits_dtype(self) -> Self:
        if self.dtype == "float":
            low, high = self.valid_range if len(self.valid_range) == 2 else (None, None)
            if not (isinstance(low, float) and isinstance(high, float) and low < high):
                raise ValueError("a float needs valid_range: [lowest, highest]")
            return self
        values = self.valid_range
        if not values or len(set(values)) < len(values) or isinstance(values[0], float):
            raise ValueError("a category needs a valid_range that lists each value once")
        if self.monotone != 0:
            raise ValueError("a category has no order, so monotone must be 0")
        if self.winsorise:
            raise ValueError("a category has no extreme values, so winsorise must be false")
        return self


class FeatureRegistry(_Entry):
    """Every raw column with a status, and the model features in the order the model sees them.

    A column that is not listed here is denied.
    """

    columns: dict[str, RawColumn]
    features: tuple[Feature, ...] = Field(min_length=1)

    @property
    def allowed_columns(self) -> tuple[str, ...]:
        """The raw columns that may be passed to the feature builder."""
        return tuple(
            name for name, column in self.columns.items() if column.status is ColumnStatus.ALLOWED
        )

    @property
    def winsorised(self) -> tuple[str, ...]:
        """The features whose extreme values are cut."""
        return tuple(feature.name for feature in self.features if feature.winsorise)

    @model_validator(mode="after")
    def _names_are_unique(self) -> Self:
        counts = Counter(feature.name for feature in self.features)
        if repeated := [name for name, count in counts.items() if count > 1]:
            raise ValueError(f"duplicate feature names: {', '.join(repeated)}")
        return self

    @model_validator(mode="after")
    def _sources_are_allowed(self) -> Self:
        for feature in self.features:
            for column in feature.source:
                if column not in self.allowed_columns:
                    raise ValueError(f"feature {feature.name} uses {column}, which is not allowed")
        return self


def load_feature_registry(path: Path) -> FeatureRegistry:
    """Read and check a registry, from `configs/` or from a model bundle."""
    return load_yaml(path, FeatureRegistry)
