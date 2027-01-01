"""Compare the grid with DiCE, offline: spec section 8.4 and ADR-013.

The service never imports this. DiCE varies the same two inputs within the same limits as the grid,
and the real feature builder and bundle score every row, so both answer the same question.
"""

import contextlib
import io
import time
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import mean, median
from typing import Any

import numpy as np
import pandas as pd

from glassbox.domain import Outcome
from glassbox.explain.counterfactuals import (
    Floats,
    Scorer,
    find_alternatives,
    payments_to_try,
)
from glassbox.features import read_latest, with_other_latest_month

PAYMENT, MONTHS = "latest_payment", "months_late"
SUGGESTIONS = 3  # As many as an applicant sees
SECONDS_FOR_DICE = 10.0


class OutOfTime(Exception):  # noqa: N818 - a result of the comparison, not an error
    """DiCE can search forever when nothing leads to approval: it draws until enough rows do."""


class PolicyAdapter:
    """Shows DiCE two plain columns, and scores them with the real bundle.

    DiCE expects the boundary at 0.5, so the probability is rescaled to put the threshold there.
    A flagged row needs a person, so it never counts as approved.
    """

    classes_ = np.array([0, 1])

    def __init__(
        self, account: pd.DataFrame, bundle: Scorer, seconds: float = float("inf")
    ) -> None:
        self.account, self.bundle = account, bundle
        self.end = time.monotonic() + seconds

    def predict_proba(self, frame: pd.DataFrame) -> Floats:
        if time.monotonic() >= self.end:
            raise OutOfTime
        payments, months = (frame[name].to_numpy(dtype="float64") for name in (PAYMENT, MONTHS))
        changed = with_other_latest_month(self.account, payments, np.round(months))
        probabilities, flags = self.bundle.score(changed)
        scaled = np.clip(probabilities / (2 * self.bundle.policy.t_low), 0, 1)
        scaled = np.where([bool(found) for found in flags], 1.0, scaled)
        return np.column_stack([1 - scaled, scaled])

    def predict(self, frame: pd.DataFrame) -> Floats:
        return (self.predict_proba(frame)[:, 1] >= 0.5).astype("float64")


@dataclass(frozen=True)
class Case:
    """What both methods made of one customer who was not approved. No value of the customer."""

    grid_found: bool
    grid_seconds: float
    grid_distance: float | None
    dice_valid: int  # Suggestions that lead to approval when they are scored again
    dice_invalid: int
    dice_seconds: float
    dice_out_of_time: bool
    dice_distance: float | None


def compare_case(
    account: pd.DataFrame,
    bundle: Scorer,
    usual: pd.DataFrame,
    *,
    seed: int,
    seconds: float = SECONDS_FOR_DICE,
) -> Case:
    """Ask both methods about one account. `usual` holds the two inputs of training customers."""
    started = time.perf_counter()
    found = find_alternatives(account, bundle, seconds=60)
    grid_seconds = time.perf_counter() - started
    payment, bill, bill_before, months = read_latest(account)
    highest = float(payments_to_try(payment, bill, bill_before)[-1])

    def distance(to_payment: float, to_months: float) -> float:
        """Add both changes, each as a share of the largest one possible."""
        paid = (to_payment - payment) / max(highest - payment, 1.0)
        return paid + (months - to_months) / max(months, 1.0)

    started = time.perf_counter()
    adapter, out_of_time = PolicyAdapter(account, bundle, seconds), False
    try:
        rows = _ask_dice(adapter, usual, (payment, highest), months, seed)
    except OutOfTime:
        rows, out_of_time = pd.DataFrame(columns=[PAYMENT, MONTHS], dtype="float64"), True
    dice_seconds = time.perf_counter() - started
    approved = np.zeros(0, dtype=bool)
    if len(rows):  # Scored again, because the success that DiCE reports is not enough
        approved = PolicyAdapter(account, bundle).predict(rows) == 0
    return Case(
        grid_found=found.outcome is Outcome.FOUND,
        grid_seconds=grid_seconds,
        grid_distance=min(
            (
                distance(
                    change.latest_payment.to if change.latest_payment else payment,
                    change.months_late.to if change.months_late else months,
                )
                for change in found.changes
            ),
            default=None,
        ),
        dice_valid=int(approved.sum()),
        dice_invalid=int((~approved).sum()),
        dice_seconds=dice_seconds,
        dice_out_of_time=out_of_time,
        dice_distance=min(
            (
                distance(float(row[PAYMENT]), float(row[MONTHS]))
                for (_, row), valid in zip(rows.iterrows(), approved, strict=True)
                if valid
            ),
            default=None,
        ),
    )


def _ask_dice(
    adapter: PolicyAdapter,
    usual: pd.DataFrame,
    payments: tuple[float, float],
    months: float,
    seed: int,
) -> pd.DataFrame:
    import dice_ml  # Here because the service does not have it
    from raiutils.exceptions import UserConfigValidationException

    present = pd.DataFrame({PAYMENT: [payments[0]], MONTHS: [months]})
    limits = {PAYMENT: list(payments), MONTHS: [0.0, months]}
    vary = [name for name, (low, high) in limits.items() if low < high]
    if not vary:
        return present.iloc[:0]
    # DiCE learns the usual values from this table, and needs both outcomes in it.
    table = usual.assign(outcome=np.arange(len(usual)) % 2)
    # DiCE prints a progress bar for every case
    with warnings.catch_warnings(), contextlib.redirect_stderr(io.StringIO()):
        warnings.simplefilter("ignore")
        explainer = dice_ml.Dice(
            dice_ml.Data(
                dataframe=table, continuous_features=[PAYMENT, MONTHS], outcome_name="outcome"
            ),
            dice_ml.Model(model=adapter, backend="sklearn"),
            method="genetic",
        )
        np.random.seed(seed)
        try:
            answer = explainer.generate_counterfactuals(
                present,
                total_CFs=SUGGESTIONS,
                desired_class=0,
                features_to_vary=vary,
                permitted_range={name: limits[name] for name in vary},
                verbose=False,
            )
        except UserConfigValidationException:  # DiCE raises this when it finds nothing.
            return present.iloc[:0]
    rows = answer.cf_examples_list[0].final_cfs_df
    if rows is None:
        return present.iloc[:0]
    result: pd.DataFrame = rows[[PAYMENT, MONTHS]].astype("float64").reset_index(drop=True)
    return result.assign(**{MONTHS: result[MONTHS].round()})  # Scored as whole months


def latest_inputs(raw: pd.DataFrame) -> pd.DataFrame:
    """Return the two inputs of many customers, from which DiCE learns what is usual."""
    payments, months = raw["PAY_AMT1"], raw["PAY_0"].clip(lower=0)
    return pd.DataFrame({PAYMENT: payments, MONTHS: months}, dtype="float64").reset_index(drop=True)


def summarise(cases: Sequence[Case]) -> dict[str, Any]:
    """Return aggregates. "Solvable" means that the grid, which tries everything, found a way."""
    solvable = [case for case in cases if case.grid_found]
    both = [case for case in solvable if case.dice_valid]
    return {
        "cases": len(cases),
        "solvable": len(solvable),
        "grid": {
            "solved": len(solvable),
            "invalid_suggestions": 0,
            "mean_seconds": round(mean(case.grid_seconds for case in cases), 3),
            "median_distance_when_both_solved": _median(both, lambda case: case.grid_distance),
        },
        "dice": {
            "solved": len(both),
            "solved_beyond_the_grid": sum(
                case.dice_valid > 0 for case in cases if not case.grid_found
            ),
            "out_of_time": sum(case.dice_out_of_time for case in cases),
            "out_of_time_although_solvable": sum(case.dice_out_of_time for case in solvable),
            "invalid_suggestions": sum(case.dice_invalid for case in cases),
            "mean_seconds": round(mean(case.dice_seconds for case in cases), 3),
            "median_distance_when_both_solved": _median(both, lambda case: case.dice_distance),
        },
    }


def _median(cases: Sequence[Case], read: Callable[[Case], float | None]) -> float | None:
    values = [value for case in cases if (value := read(case)) is not None]
    return median(values) if values else None
