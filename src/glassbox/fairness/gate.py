"""Hold the measured differences against the written limits: spec section 9.4."""

import numpy as np

from glassbox.config import FairnessLimits
from glassbox.domain import (
    Check,
    Comparison,
    FairnessCheck,
    FairnessReport,
    GateResult,
    GroupMetric,
    Interval,
)
from glassbox.fairness.metrics import Measured


def judge(
    measured: Measured, limits: FairnessLimits, active: Measured | None = None, name: str = ""
) -> FairnessReport:
    """Check every attribute. `active` is the model in use, measured on the same customers."""
    checks: list[FairnessCheck] = []
    for comparison in measured.result.comparisons:
        checks += checks_of(comparison, limits)
        if active is not None and comparison.attribute in measured.gaps:
            checks.append(_regression(comparison, measured, active, limits))
    return FairnessReport(
        measurement=measured.result,
        active_model=name if active else None,
        limits=limits.model_dump(),
        checks=tuple(checks),
    )


def result_of(check: Check, value: Interval, limit: float) -> GateResult:
    """Apply the rule for one number. A value exactly at its limit is still allowed."""
    if check is Check.APPROVAL_RATIO:
        return GateResult.WARNING if value.value < limit else GateResult.PASSED
    if check is Check.CALIBRATION:  # Too low is as wrong as too high.
        size, furthest = abs(value.value), max(abs(value.low), abs(value.high))
    else:
        size, furthest = value.value, value.high
    if size > limit:
        return GateResult.FAILED
    return GateResult.WARNING if furthest > limit else GateResult.PASSED


def checks_of(comparison: Comparison, limits: FairnessLimits) -> list[FairnessCheck]:
    """Hold one comparison against the fixed limits."""
    checks = []
    primary = comparison.differences.get(GroupMetric.APPROVAL_AMONG_REPAID)
    limit = limits.equal_opportunity_difference_max
    if primary is None:
        checks.append(
            FairnessCheck(
                check=Check.EQUAL_OPPORTUNITY,
                attribute=comparison.attribute,
                groups=(),
                value=None,
                limit=limit,
                result=GateResult.NOT_EVALUATED,
            )
        )
    else:
        pair = (primary.lowest, primary.highest)
        checks.append(_judged(Check.EQUAL_OPPORTUNITY, comparison, pair, primary.difference, limit))
    for group in comparison.groups:
        if group.metrics is not None:
            gap = group.metrics[GroupMetric.CALIBRATION_GAP]
            limit = limits.calibration_gap_max
            checks.append(_judged(Check.CALIBRATION, comparison, (group.name,), gap, limit))
    if comparison.approval_ratio is not None:
        rate = comparison.differences[GroupMetric.APPROVAL_RATE]
        pair, limit = (rate.lowest, rate.highest), limits.approval_ratio_warn_below
        checks.append(
            _judged(Check.APPROVAL_RATIO, comparison, pair, comparison.approval_ratio, limit)
        )
    return checks


def _regression(
    comparison: Comparison, measured: Measured, active: Measured, limits: FairnessLimits
) -> FairnessCheck:
    """Compare the primary gap with that of the active model, on the same resamples."""
    now = comparison.differences[GroupMetric.APPROVAL_AMONG_REPAID]
    before = active.result.comparison(comparison.attribute).differences[
        GroupMetric.APPROVAL_AMONG_REPAID
    ]
    change = measured.gaps[comparison.attribute] - active.gaps[comparison.attribute]
    low, high = np.nanquantile(change, [0.025, 0.975])
    value = Interval(
        value=now.difference.value - before.difference.value, low=float(low), high=float(high)
    )
    pair = (now.lowest, now.highest)
    return _judged(Check.REGRESSION, comparison, pair, value, limits.max_regression_vs_active)


def _judged(
    check: Check, comparison: Comparison, groups: tuple[str, ...], value: Interval, limit: float
) -> FairnessCheck:
    return FairnessCheck(
        check=check,
        attribute=comparison.attribute,
        groups=groups,
        value=value,
        limit=limit,
        result=result_of(check, value, limit),
    )
