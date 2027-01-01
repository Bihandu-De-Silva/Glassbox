"""The five checks of spec section 8.5: they pass, and each one notices its own fault."""

from collections.abc import Callable
from typing import Any

import pandas as pd
import pytest
from training import REASON_TEXTS, small_bundle, small_candidate

from glassbox.config import Language
from glassbox.domain import (
    Counterfactual,
    DelayReduction,
    Explanation,
    Lane,
    Outcome,
    PaymentIncrease,
    Score,
)
from glassbox.explain import checks
from glassbox.explain.case import explain_case
from glassbox.explain.checks import CHECKS, check_explanations, find_faults
from glassbox.modeling.bundle import Bundle

type Fault = Callable[[Explanation], Explanation]


@pytest.fixture(scope="module")
def bundle() -> Bundle:
    return small_bundle()


@pytest.fixture(scope="module")
def raw() -> pd.DataFrame:
    data = small_candidate().data
    return data.raw.loc[data.parts["policy"]]


@pytest.fixture(scope="module")
def case(raw: pd.DataFrame, bundle: Bundle) -> tuple[pd.DataFrame, Score, Lane, Explanation]:
    """A customer who was not approved, pays late, and has an alternative that needs a payment."""
    for number, score, lane in checks._sample(raw, bundle, len(raw), 0):
        row = raw.iloc[[number]]
        if lane is Lane.AUTO_APPROVE:
            continue
        found = explain_case(row, bundle, score, lane)
        if any(change.latest_payment for change in found.alternatives):
            return row, score, lane, found
    raise AssertionError("the invented customers have no such case")


def faults(case: tuple[pd.DataFrame, Score, Lane, Explanation], fault: Fault) -> set[str]:
    row, score, lane, found = case
    return find_faults(row, small_bundle(), REASON_TEXTS, score, lane, fault(found))


def test_a_sample_from_every_lane_passes_every_check(raw: pd.DataFrame, bundle: Bundle) -> None:
    counts = check_explanations(raw, bundle, REASON_TEXTS, cases=60)

    assert (counts["cases"], counts["failed"]) == (60, 0)
    assert all(counts[f"wrong_{name}"] == 0 for name in CHECKS)
    assert all(counts[lane] > 0 for lane in Lane)
    assert sum(counts[lane] for lane in Lane) == sum(counts[outcome] for outcome in Outcome) == 60
    assert counts["found"] > 0
    assert counts["none_found"] > 0


def test_the_sample_is_always_the_same(raw: pd.DataFrame, bundle: Bundle) -> None:
    first, second = ([n for n, _, _ in checks._sample(raw, bundle, 30, 0)] for _ in range(2))

    assert first == second
    assert len(set(first)) == 30


def test_the_untouched_explanation_has_no_fault(case: Any) -> None:
    assert faults(case, lambda found: found) == set()


def test_a_contribution_that_is_off_is_noticed(case: Any) -> None:
    def fault(found: Explanation) -> Explanation:
        moved = dict(found.contributions.by_feature)
        moved["limit_use"] += 1e-4
        wrong = found.contributions.model_copy(update={"by_feature": moved})
        return found.model_copy(update={"contributions": wrong})

    assert "sum" in faults(case, fault)


def test_a_missing_contribution_is_noticed(case: Any) -> None:
    def fault(found: Explanation) -> Explanation:
        parts = dict(found.contributions.by_feature)
        lost = parts.pop("limit_use")
        base = found.contributions.base + lost
        wrong = found.contributions.model_copy(update={"base": base, "by_feature": parts})
        return found.model_copy(update={"contributions": wrong})

    assert "sum" in faults(case, fault)


def test_an_alternative_that_is_not_enough_is_noticed(case: Any) -> None:
    payment = float(case[0]["PAY_AMT1"].iloc[0])
    tiny = Counterfactual(latest_payment=PaymentIncrease(from_=payment, to=payment + 0.01))

    assert faults(case, lambda found: found.model_copy(update={"alternatives": (tiny,)})) >= {
        "alternative"
    }


def test_an_alternative_from_a_wrong_start_is_noticed(case: Any) -> None:
    def fault(found: Explanation) -> Explanation:
        payment = float(case[0]["PAY_AMT1"].iloc[0])
        wrong = Counterfactual(latest_payment=PaymentIncrease(from_=payment + 1, to=payment + 2))
        return found.model_copy(update={"alternatives": (wrong,)})

    assert "fields" in faults(case, fault)


def test_a_search_that_touches_another_field_is_noticed(
    case: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    change = checks.with_other_latest_month

    def also_an_earlier_month(*arguments: Any) -> pd.DataFrame:
        return change(*arguments).assign(PAY_AMT2=1.0)

    monkeypatch.setattr(checks, "with_other_latest_month", also_an_earlier_month)

    assert "fields" in faults(case, lambda found: found)


def test_a_bill_that_does_not_follow_the_payment_is_noticed(
    case: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    change = checks.with_other_latest_month
    bill = float(case[0]["BILL_AMT1"].iloc[0])
    monkeypatch.setattr(
        checks, "with_other_latest_month", lambda *a: change(*a).assign(BILL_AMT1=bill)
    )

    assert "fields" in faults(case, lambda found: found)


def test_an_explanation_that_changes_is_noticed(case: Any) -> None:
    assert "repeat" in faults(case, lambda found: found.model_copy(update={"reasons": ()}))


def test_a_reason_without_a_sentence_is_noticed(case: Any) -> None:
    row, score, lane, found = case
    reasons = {
        code: entry
        | {
            Language.GERMAN: entry[Language.GERMAN].model_copy(
                update={"specific": " ", "general": " "}
            )
        }
        for code, entry in REASON_TEXTS.reasons.items()
    }
    texts = REASON_TEXTS.model_copy(update={"reasons": reasons})

    assert found.reasons
    assert find_faults(row, small_bundle(), texts, score, lane, found) == {"text"}


@pytest.mark.parametrize("claimed", [Outcome.NONE_FOUND, Outcome.UNAVAILABLE, Outcome.NOT_NEEDED])
def test_a_missed_solution_is_noticed(case: Any, claimed: Outcome) -> None:
    def fault(found: Explanation) -> Explanation:
        return found.model_copy(update={"outcome": claimed, "alternatives": ()})

    assert "none_found" in faults(case, fault)


def test_a_search_without_time_claims_nothing(case: Any) -> None:
    def fault(found: Explanation) -> Explanation:
        update = {"outcome": Outcome.NONE_FOUND_IN_TIME, "alternatives": ()}
        return found.model_copy(update=update)

    assert "none_found" not in faults(case, fault)


def test_a_delay_that_goes_up_cannot_even_be_written() -> None:
    with pytest.raises(ValueError, match="may only go down"):
        DelayReduction(from_=1, to=2)
