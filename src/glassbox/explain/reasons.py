"""Why the model gave this probability: spec section 8.2.

The contributions come from the model itself, in log-odds. Together with the base value they add
up to the raw score exactly, so nothing is left out and nothing is made up.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from glassbox.config.features import FeatureRegistry, ReasonGroup
from glassbox.domain import Reason, ReasonCode
from glassbox.modeling.bundle import CreditModel

MOST_REASONS = 4
SMALLEST_SHARE = 0.05  # Of everything that raised the risk
_DIGITS = 9  # Sums that differ by less are ties: their last digits are rounding errors.


@dataclass(frozen=True)
class Contributions:
    """How far each feature moved one raw score away from the base value, in log-odds."""

    base: float
    by_feature: Mapping[str, float]

    @property
    def raw_score(self) -> float:
        return self.base + sum(self.by_feature.values())

    def by_group(self, registry: FeatureRegistry) -> dict[ReasonGroup, float]:
        """Add up related features. They share the credit in an arbitrary way, their sum less."""
        groups = dict.fromkeys(ReasonGroup, 0.0)
        for feature in registry.features:
            groups[feature.reason_group] += self.by_feature[feature.name]
        return groups


def contributions(model: CreditModel, features: pd.DataFrame) -> Contributions:
    """Explain the raw score of one row of features, with extreme values cut as for the score."""
    if len(features) != 1:
        raise ValueError("contributions explain one case at a time")
    values = np.asarray(model.booster.predict(features, pred_contrib=True, validate_features=True))
    *parts, base = (float(value) for value in values[0])
    return Contributions(base, dict(zip(features.columns, parts, strict=True)))


def find_reasons(
    explained: Contributions, features: pd.DataFrame, registry: FeatureRegistry
) -> tuple[Reason, ...]:
    """Return what raised the risk the most, largest first. The features belong to one case."""
    raised = {
        group: round(value, _DIGITS)
        for group, value in explained.by_group(registry).items()
        if round(value, _DIGITS) > 0
    }
    total = sum(raised.values())
    order = list(ReasonGroup)
    ranked = sorted(raised, key=lambda group: (-raised[group], order.index(group)))
    row = features.iloc[0]
    return tuple(
        Reason(code=_code(group), specific=_FACTS[group](row))
        for group in ranked[:MOST_REASONS]
        if round(raised[group] / total, _DIGITS) >= SMALLEST_SHARE
    )


def _code(group: ReasonGroup) -> ReasonCode:
    return ReasonCode(group.value.upper())


# The specific sentence of a reason states a fact. It is only used when that fact holds. Otherwise
# somebody who never used the card could read that much of the limit is in use, because the model
# also compares a case with the average customer. A missing value never makes a fact true.
_FACTS: Mapping[ReasonGroup, Callable[[pd.Series], bool]] = {
    ReasonGroup.REPAYMENT_HISTORY: lambda row: bool(row["months_with_delay"] > 0),
    ReasonGroup.CREDIT_USE: lambda row: bool(row["limit_use"] >= 0.5),
    ReasonGroup.PAYMENT_AMOUNT: lambda row: bool(row["paid_share"] < 0.5),
}
