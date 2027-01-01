"""Compare groups of customers, with a 95% interval for every number: spec section 9.1.

Everything is computed from six sums per group. A resample only changes how often each customer
counts, so the intervals need no second way of computing anything.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

from glassbox.domain import (
    Attribute,
    Comparison,
    Difference,
    Group,
    GroupMeasurement,
    GroupMetric,
    Interval,
    Lane,
)
from glassbox.fairness.groups import OLDEST, names_of
from glassbox.modeling.metrics import Floats

MIN_ROWS, MIN_DEFAULTS = 200, 50  # A group with fewer is suppressed: spec section 9.2.
RESAMPLES = 1_000


@dataclass(frozen=True)
class Predictions:
    """What a model says about some customers, and what became of them."""

    target: npt.NDArray[np.int64]
    probability: Floats
    lanes: Sequence[Lane]
    break_even: float
    # Only for the study of thresholds per group, where one bar does not explain who is approved
    approved: npt.NDArray[np.bool_] | None = None

    def __post_init__(self) -> None:
        if not len(self.target) == len(self.probability) == len(self.lanes):
            raise ValueError("every customer needs an outcome, a probability and a lane")


@dataclass(frozen=True)
class Origin:
    """Which model was measured, and on whom."""

    model_sha256: str
    source: str
    measured_on: str


@dataclass(frozen=True)
class Measured:
    """The result, and the primary gap in every resample, to compare two models with."""

    result: GroupMeasurement
    gaps: Mapping[Attribute, Floats]


def measure_groups(
    predictions: Predictions, groups: pd.DataFrame, origin: Origin, *, seed: int
) -> Measured:
    """Measure every group. `groups` has one row for each prediction, in the same order."""
    if len(groups) != len(predictions.target):
        raise ValueError("every customer needs a group")
    sums, names = _sums(predictions, groups)
    comparisons, gaps = [], {}
    everybody = np.ones(len(predictions.target))
    observed = everybody @ sums
    resampled = _resample(sums, seed)
    for attribute in Attribute:
        places = [names.index((attribute, name)) for name in names_of(attribute)]
        comparison, gap = _compare(attribute, observed, resampled, places)
        comparisons.append(comparison)
        if gap is not None:
            gaps[attribute] = gap
    result = GroupMeasurement(
        **vars(origin),
        rows=len(everybody),
        break_even=predictions.break_even,
        seed=seed,
        too_few={f"{OLDEST} and over": int(groups["oldest"].sum())},
        comparisons=tuple(comparisons),
    )
    return Measured(result, gaps)


# The six sums of a group, in this order
_ROWS, _DEFAULTS, _APPROVED, _APPROVED_DEFAULTS, _PREDICTED, _REVIEWED = range(6)
_SUMS = 6


def _sums(
    predictions: Predictions, groups: pd.DataFrame
) -> tuple[Floats, list[tuple[Attribute, str]]]:
    """Return one column per group and sum. The total of a column is that sum."""
    bad = predictions.target.astype("float64")
    approved = (
        predictions.probability < predictions.break_even
        if predictions.approved is None
        else predictions.approved
    ).astype("float64")
    reviewed = np.array([lane is not Lane.AUTO_APPROVE for lane in predictions.lanes], "float64")
    each = np.column_stack(
        [np.ones(len(bad)), bad, approved, approved * bad, predictions.probability, reviewed]
    )
    names = [(attribute, name) for attribute in Attribute for name in names_of(attribute)]
    member = [groups[attribute.value].to_numpy() == name for attribute, name in names]
    return np.column_stack([each * inside[:, None] for inside in member]), names


def _resample(sums: Floats, seed: int) -> Floats:
    """Draw as many customers with replacement, again and again, and add up each time."""
    rng = np.random.default_rng(seed)
    rows = len(sums)
    return np.array(
        [
            np.bincount(rng.integers(rows, size=rows), minlength=rows).astype("float64") @ sums
            for _ in range(RESAMPLES)
        ]
    )


def _metrics(totals: Floats) -> dict[GroupMetric, Floats]:
    """Compute every metric from the sums of a group, for one or many resamples."""
    part = [totals[..., position] for position in range(_SUMS)]
    good = part[_ROWS] - part[_DEFAULTS]
    with np.errstate(divide="ignore", invalid="ignore"):  # Nobody approved, for example
        return {
            GroupMetric.APPROVAL_AMONG_REPAID: (part[_APPROVED] - part[_APPROVED_DEFAULTS]) / good,
            GroupMetric.CALIBRATION_GAP: (part[_PREDICTED] - part[_DEFAULTS]) / part[_ROWS],
            GroupMetric.APPROVAL_RATE: part[_APPROVED] / part[_ROWS],
            GroupMetric.DEFAULT_RATE_AMONG_APPROVED: part[_APPROVED_DEFAULTS] / part[_APPROVED],
            GroupMetric.REVIEW_SHARE: part[_REVIEWED] / part[_ROWS],
        }


def _compare(
    attribute: Attribute, observed: Floats, resampled: Floats, places: Sequence[int]
) -> tuple[Comparison, Floats | None]:
    groups: list[Group] = []
    shown: dict[str, tuple[dict[GroupMetric, Floats], dict[GroupMetric, Floats]]] = {}
    for name, place in zip(names_of(attribute), places, strict=True):
        columns = slice(place * _SUMS, (place + 1) * _SUMS)
        totals = observed[columns]
        rows = int(totals[_ROWS])
        if rows < MIN_ROWS or totals[_DEFAULTS] < MIN_DEFAULTS:
            groups.append(Group(name=name, rows=rows, metrics=None))
            continue
        shown[name] = _metrics(totals), _metrics(resampled[:, columns])
        now, again = shown[name]
        metrics = {
            metric: _interval(value, again[metric])
            for metric, value in now.items()
            if np.isfinite(value)
        }
        groups.append(Group(name=name, rows=rows, metrics=metrics))
    if len(shown) < 2:
        nothing = Comparison(
            attribute=attribute, groups=tuple(groups), differences={}, approval_ratio=None
        )
        return nothing, None

    differences = {}
    for metric in GroupMetric:
        values = {name: float(now[metric]) for name, (now, _) in shown.items()}
        if not np.isfinite(list(values.values())).all():
            continue
        # The two groups stay the same in every resample. Choosing them anew each time would turn
        # chance into a difference.
        highest, lowest = max(values, key=lambda n: values[n]), min(values, key=lambda n: values[n])
        differences[metric] = Difference(
            highest=highest,
            lowest=lowest,
            difference=_interval(
                values[highest] - values[lowest], _apart(shown, metric, highest, lowest)
            ),
        )
    rate = differences[GroupMetric.APPROVAL_RATE]
    (high, high_again), (low, low_again) = shown[rate.highest], shown[rate.lowest]
    ratio = None
    if high[GroupMetric.APPROVAL_RATE] > 0:
        ratio = _interval(
            low[GroupMetric.APPROVAL_RATE] / high[GroupMetric.APPROVAL_RATE],
            low_again[GroupMetric.APPROVAL_RATE] / high_again[GroupMetric.APPROVAL_RATE],
        )
    primary = differences[GroupMetric.APPROVAL_AMONG_REPAID]
    comparison = Comparison(
        attribute=attribute, groups=tuple(groups), differences=differences, approval_ratio=ratio
    )
    gap = _apart(shown, GroupMetric.APPROVAL_AMONG_REPAID, primary.highest, primary.lowest)
    return comparison, gap


def _apart(
    shown: Mapping[str, tuple[dict[GroupMetric, Floats], dict[GroupMetric, Floats]]],
    metric: GroupMetric,
    highest: str,
    lowest: str,
) -> Floats:
    return shown[highest][1][metric] - shown[lowest][1][metric]


def _interval(value: npt.ArrayLike, resampled: Floats) -> Interval:
    low, high = np.nanquantile(resampled, [0.025, 0.975])
    return Interval(value=float(np.asarray(value)), low=float(low), high=float(high))
