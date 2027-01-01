"""The fairness gate has to notice a disparity that was put into the data on purpose."""

import importlib

import numpy as np
import pytest
from fairness_cases import BIASED, FAIR, trained_with
from training import CONFIGS

from glassbox.config import load_policy_assumptions
from glassbox.data.synthetic import PLANTED_AGAINST


def gap(bias_strength: float) -> float:
    """How much rarer one group is approved, among the people who repaid."""
    case = trained_with(bias_strength)
    approved = case.probability < load_policy_assumptions(CONFIGS / "policy.yaml").break_even
    repaid = case.data.rows("policy")[1].to_numpy() == 0
    group = case.protected["SEX"].to_numpy() == PLANTED_AGAINST
    return float(approved[repaid & ~group].mean() - approved[repaid & group].mean())


def test_a_stronger_bias_gives_a_larger_gap() -> None:
    gaps = [gap(strength) for strength in (FAIR, 0.2, BIASED)]

    assert abs(gaps[0]) < 0.02
    assert gaps[1] == pytest.approx(0.09, abs=0.03)
    assert gaps[2] == pytest.approx(0.18, abs=0.04)


def test_the_biased_model_never_saw_a_protected_column() -> None:
    case = trained_with(BIASED)

    assert not {"SEX", "AGE"} & {*case.data.raw.columns, *case.data.features.columns}
    assert case.result.model.booster.feature_name() == list(case.data.features.columns)
    assert not np.isin(["SEX", "AGE"], case.data.registry.allowed_columns).any()


@pytest.mark.xfail(raises=ImportError, reason="the gate arrives with M5-03")
def test_the_gate_passes_the_fair_model_and_stops_the_biased_one() -> None:
    check = importlib.import_module("glassbox.fairness.gate").check_fairness

    assert not check(trained_with(FAIR)).failed
    assert check(trained_with(BIASED)).failed
