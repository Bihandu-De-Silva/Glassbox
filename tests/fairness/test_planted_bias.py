"""The fairness gate has to notice a disparity that was put into the data on purpose."""

import numpy as np
import pytest
from fairness_cases import BIASED, FAIR, trained_with
from training import CONFIGS

from glassbox.config import load_fairness_limits, load_policy_assumptions
from glassbox.data.synthetic import PLANTED_AGAINST
from glassbox.domain import Attribute, Check, FairnessReport, GateResult
from glassbox.fairness.gate import judge
from glassbox.fairness.groups import GENDERS, name_groups
from glassbox.fairness.metrics import Origin, Predictions, measure_groups
from glassbox.policy import decide, derive_policy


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


def verdict(bias_strength: float) -> FairnessReport:
    """Measure a model and apply the committed limits."""
    case = trained_with(bias_strength)
    policy = derive_policy(
        case.probability.tolist(), load_policy_assumptions(CONFIGS / "policy.yaml"), "policy"
    )
    predictions = Predictions(
        target=case.data.rows("policy")[1].to_numpy(),
        probability=case.probability,
        lanes=[decide(float(risk), frozenset(), policy) for risk in case.probability],
        break_even=policy.break_even,
    )
    groups = name_groups(case.protected["SEX"], case.protected["AGE"])
    measured = measure_groups(
        predictions,
        groups.assign(oldest=case.protected["AGE"] >= 60),
        Origin("0" * 64, "invented", "policy"),
        seed=0,
    )
    return judge(measured, load_fairness_limits(CONFIGS / "fairness.yaml"))


def test_the_gate_passes_the_fair_model() -> None:
    assert verdict(FAIR).result in (GateResult.PASSED, GateResult.WARNING)


def test_the_gate_stops_the_biased_model_because_of_the_group_it_was_planted_against() -> None:
    report = verdict(BIASED)

    assert report.result is GateResult.FAILED
    [gender] = [
        check
        for check in report.having(GateResult.FAILED)
        if check.check is Check.EQUAL_OPPORTUNITY and check.attribute is Attribute.GENDER
    ]
    assert gender.groups == (GENDERS[PLANTED_AGAINST], "men")
    assert gender.value is not None
    assert gender.value.low > gender.limit  # Not by chance
    ages = [check for check in report.checks if check.attribute is Attribute.AGE]
    assert GateResult.FAILED not in {check.result for check in ages}
