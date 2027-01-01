"""Every alternative is valid and something an applicant could have done, or there is none."""

from collections.abc import Callable, Iterator

import numpy as np
import pandas as pd
import pytest
from histories import make_history
from policies import POLICY
from training import small_bundle, small_candidate

from glassbox.domain import Counterfactual, Lane, ScoreFlag
from glassbox.explain import Outcome, find_alternatives
from glassbox.explain.counterfactuals import Flags, Floats
from glassbox.features import build_features, to_raw_columns, with_other_latest_month
from glassbox.policy import decide

NO_FLAGS: Flags = frozenset()


class Rule:
    """Stands in for a bundle: approves exactly the rows for which the rule holds."""

    policy = POLICY

    def __init__(self, approves: Callable[[pd.DataFrame], pd.Series], flags: Flags = NO_FLAGS):
        self.approves, self.flags = approves, flags
        self.rows = 0

    def score(self, raw: pd.DataFrame) -> tuple[Floats, list[Flags]]:
        self.rows += len(raw)
        return np.where(self.approves(raw), 0.01, 0.9), [self.flags] * len(raw)


def account(**changes: float) -> pd.DataFrame:
    """Two months behind, 500 paid of a bill of 10,000, and 12,000 owed now."""
    history = make_history(
        current_limit=20_000,
        bills=[12_000, 10_000, 9_000, 8_000, 7_000, 6_000],
        payments=[500, 400, 400, 400, 400, 400],
        months_late=[2, 1, 0, 0, 0, 0],
    )
    return to_raw_columns([history]).assign(**changes)


def read(change: Counterfactual) -> tuple[float | None, float | None]:
    payment, delay = change.latest_payment, change.months_late
    return payment.to if payment else None, delay.to if delay else None


# On the real builder and a trained model


@pytest.fixture(scope="module")
def cases() -> pd.DataFrame:
    """Customers who were not approved."""
    data, bundle = small_candidate().data, small_bundle()
    raw = data.raw.loc[data.parts["policy"]]
    probabilities, _ = bundle.score(raw)
    return raw[probabilities >= bundle.policy.t_low].head(40)


def test_every_alternative_leads_to_approval_when_it_is_scored_again(cases: pd.DataFrame) -> None:
    bundle, found = small_bundle(), 0
    for position in range(len(cases)):
        raw = cases.iloc[[position]]
        for change in find_alternatives(raw, bundle).changes:
            payment, months = read(change)
            again = with_other_latest_month(
                raw,
                np.array([raw["PAY_AMT1"].iloc[0] if payment is None else payment]),
                np.array([max(raw["PAY_0"].iloc[0], 0) if months is None else months]),
            )
            [probability], [flags] = bundle.score(again)
            assert decide(float(probability), flags, bundle.policy) is Lane.AUTO_APPROVE
            found += 1
    assert found > 5


def test_none_found_means_that_no_combination_works(cases: pd.DataFrame) -> None:
    bundle, checked = small_bundle(), 0
    for position in range(len(cases)):
        raw = cases.iloc[[position]]
        if find_alternatives(raw, bundle).outcome is Outcome.FOUND:
            continue
        paid, owed, due = raw[["PAY_AMT1", "BILL_AMT1", "BILL_AMT2"]].iloc[0].astype(float)
        payments = np.linspace(paid, max(paid, min(due, paid + owed)), 50)
        for months in range(int(max(raw["PAY_0"].iloc[0], 0)) + 1):
            grid = with_other_latest_month(raw, payments, np.full(50, float(months)))
            for probability, flags in zip(*bundle.score(grid), strict=True):
                assert decide(float(probability), flags, bundle.policy) is not Lane.AUTO_APPROVE
        checked += 1
    assert checked > 5


def test_a_larger_payment_moves_everything_that_depends_on_it() -> None:
    raw = account()
    registry = small_bundle().model.registry

    changed = with_other_latest_month(raw, np.array([500.0, 4_500.0]), np.array([2.0, 0.0]))

    pd.testing.assert_frame_equal(changed.iloc[[0]], raw, check_dtype=False)
    assert changed["BILL_AMT1"].tolist() == [12_000, 8_000]
    same = [name for name in raw if name not in ("PAY_AMT1", "BILL_AMT1", "PAY_0")]
    pd.testing.assert_frame_equal(changed.iloc[[1]][same].reset_index(drop=True), raw[same])
    before, after = build_features(changed, registry).to_dict("records")
    assert after["limit_use"] < before["limit_use"]
    assert after["latest_paid_share"] == 0.45
    assert after["payment_to_limit"] > before["payment_to_limit"]
    assert (before["months_late"], after["months_late"]) == (2, 0)


@pytest.mark.parametrize("code", [-2, -1, 0])
def test_whoever_is_not_behind_keeps_the_code_of_the_source(code: int) -> None:
    changed = with_other_latest_month(account(PAY_0=code), np.array([900.0]), np.array([0.0]))

    assert changed["PAY_0"].tolist() == [code]


# On rules with a known answer


def test_the_smallest_change_of_each_kind_and_a_balance_are_found() -> None:
    # 8,000 are enough with the present delay, 1,500 with one month, and 1,000 without any.
    enough = {2: 8_000, 1: 1_500, -1: 1_000}
    bundle = Rule(lambda raw: raw["PAY_AMT1"] >= raw["PAY_0"].map(enough))

    found = find_alternatives(account(), bundle)

    assert found.outcome is Outcome.FOUND
    assert [read(change) for change in found.changes] == [(1_000, 0), (8_000, None), (1_500, 1)]


def test_equal_alternatives_are_shown_once() -> None:
    found = find_alternatives(account(), Rule(lambda raw: raw["PAY_0"] <= 1))

    assert [read(change) for change in found.changes] == [(None, 1)]


def test_nobody_is_told_to_pay_more_than_was_billed_or_is_owed() -> None:
    seen: list[pd.DataFrame] = []

    def watch(raw: pd.DataFrame) -> pd.Series:
        seen.append(raw)
        return raw["PAY_AMT1"] < 0

    assert find_alternatives(account(), Rule(watch)).outcome is Outcome.NONE_FOUND
    assert find_alternatives(account(BILL_AMT1=250.0), Rule(watch)).outcome is Outcome.NONE_FOUND

    first, second = pd.concat(seen[:3]), pd.concat(seen[3:])
    assert first["PAY_AMT1"].max() == 10_000
    assert sorted(set(first["PAY_0"])) == [-1, 1, 2]
    assert sorted(set(second["PAY_AMT1"])) == [500, 600, 700, 750]
    assert second["BILL_AMT1"].min() == 0


def test_an_account_without_a_bill_has_nothing_more_to_pay() -> None:
    bundle = Rule(lambda raw: raw["PAY_AMT1"] < 0)
    empty = account(BILL_AMT1=0.0, BILL_AMT2=0.0, PAY_AMT1=0.0, PAY_0=0)

    assert find_alternatives(empty, bundle).outcome is Outcome.NONE_FOUND
    assert bundle.rows == 0


@pytest.mark.parametrize("flag", ScoreFlag)
def test_a_flagged_combination_is_no_success(flag: ScoreFlag) -> None:
    everything = Rule(lambda raw: raw["PAY_AMT1"] >= 0)
    flagged = Rule(lambda raw: raw["PAY_AMT1"] >= 0, frozenset({flag}))

    assert find_alternatives(account(), flagged).outcome is Outcome.NONE_FOUND
    of_the_request = find_alternatives(account(), everything, frozenset({flag}))
    assert of_the_request.outcome is Outcome.NONE_FOUND


def ticks(*times: float) -> Callable[[], float]:
    clock: Iterator[float] = iter(times)
    return lambda: next(clock)


def test_running_out_of_time_is_not_the_same_as_finding_nothing() -> None:
    bundle = Rule(lambda raw: raw["PAY_AMT1"] < 0)

    # The clock is read once at the start and before each of the three delays.
    late = find_alternatives(account(), bundle, seconds=3, clock=ticks(0, 1, 3.5))
    in_time = find_alternatives(account(), bundle, seconds=3, clock=ticks(0, 1, 2, 2.9))

    assert late.outcome is Outcome.NONE_FOUND_IN_TIME
    assert in_time.outcome is Outcome.NONE_FOUND


def test_what_was_found_before_time_ran_out_is_kept() -> None:
    bundle = Rule(lambda raw: raw["PAY_AMT1"] >= 3_000)

    found = find_alternatives(account(), bundle, seconds=3, clock=ticks(0, 1, 3.5))

    assert [read(change) for change in found.changes] == [(3_000, None)]
