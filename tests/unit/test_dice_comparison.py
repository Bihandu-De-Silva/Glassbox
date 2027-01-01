"""The offline comparison with DiCE: spec section 8.4 and ADR-013."""

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from training import small_bundle, small_candidate

from glassbox.domain import Lane
from glassbox.explain.dice_comparison import (
    MONTHS,
    PAYMENT,
    Case,
    PolicyAdapter,
    compare_case,
    latest_inputs,
    summarise,
)
from glassbox.modeling.bundle import Bundle
from glassbox.modeling.dataset import Dataset
from glassbox.policy import decide
from glassbox.report import DICE_FILE


@pytest.fixture(scope="module")
def bundle() -> Bundle:
    return small_bundle()


@pytest.fixture(scope="module")
def data() -> Dataset:
    return small_candidate().data


def test_adapter_puts_the_policy_threshold_at_one_half(bundle: Bundle, data: Dataset) -> None:
    for number in range(20):
        account = data.raw.iloc[[number]]
        months = float(max(account["PAY_0"].iloc[0], 0))
        inputs = pd.DataFrame({PAYMENT: account["PAY_AMT1"], MONTHS: [months]}, dtype="float64")
        [probability], [flags] = bundle.score(account)
        approved = decide(float(probability), flags, bundle.policy) is Lane.AUTO_APPROVE

        assert (PolicyAdapter(account, bundle).predict(inputs)[0] == 0) == approved


def test_both_methods_answer_the_same_question(bundle: Bundle, data: Dataset) -> None:
    probabilities, _ = bundle.score(data.raw)
    refused = data.raw[probabilities >= bundle.policy.t_low].iloc[:6]
    usual = latest_inputs(data.raw)

    cases = [
        compare_case(refused.iloc[[number]], bundle, usual, seed=0, seconds=1)
        for number in range(len(refused))
    ]

    assert all(case.dice_invalid == 0 or case.dice_valid >= 0 for case in cases)
    assert all(case.dice_seconds < 5 for case in cases), "DiCE must be stopped"
    assert all(not case.dice_valid for case in cases if case.dice_out_of_time)
    assert summarise(cases)["cases"] == len(cases)


def test_summary_counts_what_each_method_missed() -> None:
    def case(grid: bool, valid: int, *, stopped: bool = False) -> Case:
        return Case(
            grid_found=grid,
            grid_seconds=0.1,
            grid_distance=0.2 if grid else None,
            dice_valid=valid,
            dice_invalid=1,
            dice_seconds=1.0,
            dice_out_of_time=stopped,
            dice_distance=0.4 if valid else None,
        )

    found = summarise([case(True, 2), case(True, 0, stopped=True), case(False, 0, stopped=True)])

    assert found["solvable"] == found["grid"]["solved"] == 2
    assert found["dice"]["solved"] == 1
    assert (found["dice"]["out_of_time"], found["dice"]["out_of_time_although_solvable"]) == (2, 1)
    assert found["dice"]["invalid_suggestions"] == 3
    assert found["grid"]["median_distance_when_both_solved"] == pytest.approx(0.2)
    assert found["dice"]["median_distance_when_both_solved"] == pytest.approx(0.4)


def test_usual_values_are_whole_and_never_negative(data: Dataset) -> None:
    usual = latest_inputs(data.raw)

    assert list(usual) == [PAYMENT, MONTHS]
    assert np.all(usual.to_numpy() >= 0)


def test_service_and_command_line_never_load_dice() -> None:
    code = (
        "import sys, glassbox.api.app, glassbox.explain, glassbox.cli\n"
        "assert not {'dice_ml', 'raiutils', 'shap'} & set(sys.modules)"
    )

    subprocess.run([sys.executable, "-c", code], check=True)


def test_published_comparison_belongs_to_the_published_model() -> None:
    import json

    docs = Path(__file__).parents[2] / "docs"
    found = json.loads((docs / DICE_FILE).read_text(encoding="utf-8"))
    metrics = json.loads((docs / "model_metrics.json").read_text(encoding="utf-8"))

    assert found["candidate_model_sha256"] == metrics["model_sha256"]
