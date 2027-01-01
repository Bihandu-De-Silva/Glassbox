"""How good a model is, with a 95% interval for every number: spec section 6.3.

Accuracy is missing on purpose. Always predicting "no default" would reach about 78%.
"""

from dataclasses import dataclass
from typing import Self

import numpy as np
import numpy.typing as npt

type Floats = npt.NDArray[np.float64]

RESAMPLES = 1_000
BINS = 10
METRICS = (
    "roc_auc",
    "pr_auc",
    "brier_score",
    "log_loss",
    "calibration_error",
    "expected_profit",
    "approval_rate",
    "default_rate_among_approved",
)


@dataclass(frozen=True)
class Economics:
    """What a decision is worth. Margin and loss are assumptions, not facts about any lender.

    The threshold is a value from outside, because this package may not import the policy.
    """

    threshold: float  # Everybody below it is approved.
    margin: float
    loss_given_default: float


@dataclass(frozen=True)
class Estimate:
    """A number and the interval that holds 95% of its values in resampled data."""

    value: float
    low: float
    high: float

    def __str__(self) -> str:
        return f"{self.value:.4f} ({self.low:.4f} to {self.high:.4f})"


class _Scores:
    """Predictions grouped by equal value, so that every resample only needs new weights."""

    def __init__(self, target: Floats, probability: Floats, economics: Economics) -> None:
        self.values, self.group = np.unique(probability, return_inverse=True)
        self.target = target
        self.economics = economics
        self.approved = self.values < economics.threshold
        clipped = np.clip(self.values, 1e-15, 1 - 1e-15)
        self.loss_if_default, self.loss_if_not = -np.log(clipped), -np.log1p(-clipped)

    @classmethod
    def of(cls, target: npt.ArrayLike, probability: npt.ArrayLike, economics: Economics) -> Self:
        labels = np.asarray(target, dtype="float64")
        scores = np.asarray(probability, dtype="float64")
        if labels.shape != scores.shape or labels.ndim != 1:
            raise ValueError("every row needs one label and one probability")
        if not np.isin(labels, (0, 1)).all() or labels.min() == labels.max():
            raise ValueError("the labels must be 0 and 1, and both must occur")
        if not ((scores >= 0) & (scores <= 1)).all():
            raise ValueError("every probability must be from 0 to 1")
        return cls(labels, scores, economics)

    def measure(self, weights: Floats) -> Floats:
        """Return every metric, in the order of METRICS. A weight says how often a row counts."""
        rows = np.bincount(self.group, weights, minlength=len(self.values))
        bad = np.bincount(self.group, weights * self.target, minlength=len(self.values))
        good = rows - bad
        total, defaults = rows.sum(), bad.sum()

        # The share of pairs in which the customer who defaulted has the higher score
        pairs = defaults * good.sum()  # A tiny resample may hold one kind of outcome only.
        ranked = (bad * (np.cumsum(good) - good / 2)).sum() / pairs if pairs > 0 else np.nan
        # Average precision, from the highest score down
        found, seen = np.cumsum(bad[::-1]), np.cumsum(rows[::-1])
        precision = np.divide(found, seen, out=np.zeros_like(found), where=seen > 0)
        brier = (bad * (1 - self.values) ** 2 + good * self.values**2).sum() / total
        log_loss = (bad * self.loss_if_default + good * self.loss_if_not).sum() / total

        approved = rows[self.approved].sum()
        approved_bad = bad[self.approved].sum()
        gained = self.economics.margin * (approved - approved_bad)
        lost = self.economics.loss_given_default * approved_bad
        return np.array(
            [
                ranked,
                (bad[::-1] * precision).sum() / defaults if defaults > 0 else np.nan,
                brier,
                log_loss,
                _calibration_error(rows, bad, self.values),
                (gained - lost) / total,
                approved / total,
                approved_bad / approved if approved > 0 else np.nan,
            ]
        )


def _calibration_error(rows: Floats, bad: Floats, values: Floats) -> float:
    """Expected calibration error with bins of equal count. Equal scores share a bin."""
    gap = np.bincount(_bin_of(rows), rows * values - bad, minlength=BINS)
    return float(np.abs(gap).sum() / rows.sum())


def _bin_of(rows: Floats) -> npt.NDArray[np.int64]:
    middle = (np.cumsum(rows) - rows / 2) / rows.sum()
    return np.minimum((middle * BINS).astype("int64"), BINS - 1)


@dataclass(frozen=True)
class Bin:
    """Customers with a similar probability: what was predicted, and what happened."""

    rows: int
    predicted: float
    observed: Estimate


def reliability(target: npt.ArrayLike, probability: npt.ArrayLike) -> list[Bin]:
    """Return the bins of the calibration error, from the lowest probability to the highest."""
    values, group = np.unique(np.asarray(probability, dtype="float64"), return_inverse=True)
    rows = np.bincount(group).astype("float64")
    bad = np.bincount(group, np.asarray(target, dtype="float64"))
    place = _bin_of(rows)
    bins = []
    for number in np.unique(place):
        here = place == number
        count, defaults = rows[here].sum(), bad[here].sum()
        bins.append(
            Bin(
                rows=int(count),
                predicted=float((rows * values)[here].sum() / count),
                observed=_share(float(defaults), float(count)),
            )
        )
    return bins


def _share(part: float, whole: float) -> Estimate:
    """Return a share with its 95% Wilson interval, which also works close to 0 and 1."""
    z, share = 1.96, part / whole
    middle = (share + z**2 / (2 * whole)) / (1 + z**2 / whole)
    half = z / (1 + z**2 / whole) * np.sqrt(share * (1 - share) / whole + z**2 / (4 * whole**2))
    return Estimate(share, max(0.0, float(middle - half)), min(1.0, float(middle + half)))


def measure(
    target: npt.ArrayLike, probability: npt.ArrayLike, economics: Economics, *, seed: int
) -> dict[str, Estimate]:
    """Measure one model."""
    scores = _Scores.of(target, probability, economics)
    rows = len(scores.target)
    resampled = np.array([scores.measure(weights) for weights in _resamples(rows, seed)])
    return _estimates(scores.measure(np.ones(rows)), resampled)


def compare(
    target: npt.ArrayLike,
    probability: npt.ArrayLike,
    reference: npt.ArrayLike,
    economics: Economics,
    *,
    seed: int,
) -> dict[str, Estimate]:
    """Measure by how much a model exceeds a reference on the same rows.

    Both are measured on the same resamples. What makes a resample easy or hard then cancels
    out, so this interval is narrower than the two single ones suggest.
    """
    model = _Scores.of(target, probability, economics)
    other = _Scores.of(target, reference, economics)
    rows = len(model.target)
    resampled = [model.measure(w) - other.measure(w) for w in _resamples(rows, seed)]
    everyone = np.ones(rows)
    return _estimates(model.measure(everyone) - other.measure(everyone), np.array(resampled))


def calibration_error_by_chance(probability: npt.ArrayLike, *, seed: int) -> float:
    """Return the error that a perfectly calibrated model exceeds in 5% of samples this large.

    The outcomes are drawn from the probabilities themselves, so any error is chance alone.
    """
    values = np.sort(np.asarray(probability, dtype="float64"))
    rng = np.random.default_rng(seed)
    one_each = np.ones(len(values))
    errors = [
        _calibration_error(one_each, (rng.random(len(values)) < values).astype("float64"), values)
        for _ in range(RESAMPLES)
    ]
    return float(np.quantile(errors, 0.95))


def _resamples(rows: int, seed: int) -> list[Floats]:
    """How often each row occurs when as many rows are drawn with replacement."""
    rng = np.random.default_rng(seed)
    return [
        np.bincount(rng.integers(rows, size=rows), minlength=rows).astype("float64")
        for _ in range(RESAMPLES)
    ]


def _estimates(values: Floats, resampled: Floats) -> dict[str, Estimate]:
    """Leave out what does not exist, such as the default rate among nobody."""
    estimates = {}
    for name, value, column in zip(METRICS, values, resampled.T, strict=True):
        if np.isfinite(value):
            low, high = np.nanquantile(column, [0.025, 0.975])
            estimates[name] = Estimate(float(value), float(low), float(high))
    return estimates
