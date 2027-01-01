"""The rule of the gate at its limits, and what a report says about the checks."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from training import CONFIGS

from glassbox.config import ConfigError, load_fairness_limits
from glassbox.domain import (
    Attribute,
    Check,
    GateResult,
    Interval,
    Lane,
)
from glassbox.fairness.gate import judge, result_of
from glassbox.fairness.groups import name_groups
from glassbox.fairness.metrics import Measured, Origin, Predictions, measure_groups

LIMITS = load_fairness_limits(CONFIGS / "fairness.yaml")


def measured_pair(men: float, women: float, women_rows: int = 10_000) -> Measured:
    """Two groups of one age in which these shares of the people who repaid are approved."""
    parts = []
    for sex, share, rows in ((1, men, 10_000), (2, women, women_rows)):
        repaid = np.arange(rows) >= rows * 0.2
        approved_share = share * 0.8
        # So that the average risk is the 20 percent that did not repay
        refused_risk = (0.2 - approved_share * 0.1) / (1 - approved_share)
        approved = np.arange(rows) - rows * 0.2 < share * rows * 0.8
        parts.append(
            pd.DataFrame(
                {"SEX": sex, "bad": ~repaid, "p": np.where(repaid & approved, 0.1, refused_risk)}
            )
        )
    table = pd.concat(parts, ignore_index=True)
    predictions = Predictions(
        table["bad"].to_numpy(dtype="int64"),
        table["p"].to_numpy(),
        [Lane.BORDERLINE] * len(table),
        0.18,
    )
    groups = name_groups(table["SEX"], pd.Series(35, index=table.index)).assign(oldest=False)
    return measure_groups(predictions, groups, Origin("0" * 64, "invented", "policy"), seed=0)


def test_the_committed_limits_are_those_of_the_specification() -> None:
    assert LIMITS.model_dump() == {
        "equal_opportunity_difference_max": 0.05,
        "calibration_gap_max": 0.02,
        "max_regression_vs_active": 0.01,
        "approval_ratio_warn_below": 0.80,
    }


@pytest.mark.parametrize("check", [Check.EQUAL_OPPORTUNITY, Check.REGRESSION, Check.CALIBRATION])
@pytest.mark.parametrize(
    ("value", "high", "result"),
    [
        (0.0499, 0.05, GateResult.PASSED),
        (0.05, 0.05, GateResult.PASSED),
        (0.0499, 0.0501, GateResult.WARNING),
        (0.05, 0.09, GateResult.WARNING),
        (0.0501, 0.09, GateResult.FAILED),
    ],
)
def test_the_point_estimate_fails_and_the_interval_warns(
    check: Check, value: float, high: float, result: GateResult
) -> None:
    assert result_of(check, Interval(value=value, low=0, high=high), 0.05) is result


@pytest.mark.parametrize(
    ("value", "low", "result"),
    [
        (-0.02, -0.02, GateResult.PASSED),
        (-0.02, -0.03, GateResult.WARNING),
        (-0.021, -0.03, GateResult.FAILED),
    ],
)
def test_a_risk_that_is_too_low_counts_like_one_that_is_too_high(
    value: float, low: float, result: GateResult
) -> None:
    assert result_of(Check.CALIBRATION, Interval(value=value, low=low, high=0), 0.02) is result


@pytest.mark.parametrize(
    ("value", "result"), [(0.79, GateResult.WARNING), (0.80, GateResult.PASSED)]
)
def test_the_ratio_of_approval_rates_never_fails(value: float, result: GateResult) -> None:
    interval = Interval(value=value, low=0.1, high=1)

    assert result_of(Check.APPROVAL_RATIO, interval, 0.80) is result


def test_the_first_model_is_held_to_the_fixed_limits_only() -> None:
    report = judge(measured_pair(0.80, 0.79), LIMITS)

    assert report.active_model is None
    assert Check.REGRESSION not in {check.check for check in report.checks}


@pytest.mark.parametrize(
    ("women", "result"), [(0.79, GateResult.PASSED), (0.77, GateResult.FAILED)]
)
def test_a_gap_may_not_grow_much_beyond_that_of_the_active_model(
    women: float, result: GateResult
) -> None:
    active = measured_pair(0.80, 0.79)

    report = judge(measured_pair(0.80, women), LIMITS, active, "earlier")

    assert report.active_model == "earlier"
    [found] = [
        check
        for check in report.checks
        if check.check is Check.REGRESSION and check.attribute is Attribute.GENDER
    ]
    assert found.value is not None
    assert found.value.value == pytest.approx(0.79 - women, abs=1e-3)
    assert found.result is result


def test_a_comparison_that_was_not_possible_is_not_a_pass() -> None:
    small = measured_pair(0.80, 0.79, women_rows=100)

    report = judge(small, LIMITS)

    assert report.result is GateResult.NOT_EVALUATED
    assert "too few groups" in str(report.having(GateResult.NOT_EVALUATED)[0])


def test_a_missing_or_unknown_limit_is_refused(tmp_path: Path) -> None:
    text = (CONFIGS / "fairness.yaml").read_text(encoding="utf-8")
    for changed in (text.replace("calibration_gap_max", "calibration_gap"), "{}"):
        (tmp_path / "fairness.yaml").write_text(changed, encoding="utf-8")
        with pytest.raises(ConfigError, match="calibration_gap_max"):
            load_fairness_limits(tmp_path / "fairness.yaml")
