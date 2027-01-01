"""Why the model gave this probability: spec section 8.2.

The contributions come from the model itself, in log-odds. Together with the base value they add
up to the raw score exactly, so nothing is left out and nothing is made up.
"""

from collections.abc import Callable, Mapping

import numpy as np
import pandas as pd

from glassbox.config.features import FeatureRegistry, ReasonGroup
from glassbox.domain import Contributions, Reason, ReasonCode
from glassbox.features import build_features, winsorise
from glassbox.modeling.bundle import CreditModel

MOST_REASONS = 4
SMALLEST_SHARE = 0.05  # Of everything that raised the risk
LATEST_STATUS = "months_late"  # The only feature that is `PAY_0` and nothing else
MOST_FROM_ONE_INPUT = 0.5
_DIGITS = 9  # Sums that differ by less are ties: their last digits are rounding errors.


def by_group(explained: Contributions, registry: FeatureRegistry) -> dict[ReasonGroup, float]:
    """Add up related features. They share the credit in an arbitrary way, their sum less."""
    groups = dict.fromkeys(ReasonGroup, 0.0)
    for feature in registry.features:
        groups[feature.reason_group] += explained.by_feature[feature.name]
    return groups


def contributions(model: CreditModel, features: pd.DataFrame) -> Contributions:
    """Explain the raw score of one row of features, with extreme values cut as for the score."""
    if len(features) != 1:
        raise ValueError("this explains one case at a time")
    [explained] = explain_all(model, features)
    return explained


def explain_all(model: CreditModel, features: pd.DataFrame) -> list[Contributions]:
    """Explain many rows at once, which is faster for a report."""
    values = np.asarray(model.booster.predict(features, pred_contrib=True, validate_features=True))
    return [
        Contributions(base=base, by_feature=dict(zip(features.columns, parts, strict=True)))
        for *parts, base in values.tolist()
    ]


def latest_status_share(explained: Contributions) -> float:
    """Return how much of everything that raised the risk is the latest repayment status alone.

    Two more features contain the status, together with five earlier ones: the longest delay and
    the number of months with a delay. Their part is not counted, so the true share is higher.
    """
    raised = {name: value for name, value in explained.by_feature.items() if value > 0}
    return raised.get(LATEST_STATUS, 0.0) / sum(raised.values()) if raised else 0.0


def latest_status_decides(explained: Contributions) -> bool:
    """Say whether an officer should know that one input almost made this result alone."""
    return latest_status_share(explained) > MOST_FROM_ONE_INPUT


def find_reasons(
    explained: Contributions, features: pd.DataFrame, registry: FeatureRegistry
) -> tuple[Reason, ...]:
    """Return what raised the risk the most, largest first. The features belong to one case."""
    raised = {
        group: round(value, _DIGITS)
        for group, value in by_group(explained, registry).items()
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


def reasons_of(raw: pd.DataFrame, model: CreditModel) -> tuple[Reason, ...]:
    """Find the reasons for one account from its raw columns, without looking for alternatives."""
    features = winsorise(build_features(raw, model.registry), model.registry, model.limits)
    return find_reasons(contributions(model, features), features, model.registry)
