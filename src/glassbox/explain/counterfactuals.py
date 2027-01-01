"""What would have led to automatic approval: spec sections 8.3 and 8.4.

Only two things can change, both about recent repayment: a larger latest payment and fewer months
behind. Every sensible combination is tried, so "none found" has an exact meaning.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

import numpy as np
import numpy.typing as npt
import pandas as pd

from glassbox.config import PolicySettings
from glassbox.domain import (
    Counterfactual,
    DelayReduction,
    Lane,
    PaymentIncrease,
    ScoreFlag,
)
from glassbox.features import read_latest, with_other_latest_month
from glassbox.policy import decide

STEP = 100.0  # An amount that somebody would recognise
SECONDS = 3.0
_ROWS_AT_ONCE = 10_000  # Small enough to look at the clock in between

type Floats = npt.NDArray[np.float64]
type Flags = frozenset[ScoreFlag]


class Scorer(Protocol):
    """What the search needs of a bundle."""

    @property
    def policy(self) -> PolicySettings: ...

    def score(self, raw: pd.DataFrame) -> tuple[Floats, list[Flags]]: ...


class Outcome(StrEnum):
    FOUND = "found"
    NONE_FOUND = "none_found"  # No combination on the grid leads to approval.
    NONE_FOUND_IN_TIME = "none_found_in_time"  # Not every combination was tried.


@dataclass(frozen=True)
class Alternatives:
    outcome: Outcome
    changes: tuple[Counterfactual, ...] = ()


@dataclass(frozen=True)
class _Option:
    payment: float
    months_late: float


def find_alternatives(
    raw: pd.DataFrame,
    bundle: Scorer,
    request_flags: Flags = frozenset(),
    *,
    seconds: float = SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> Alternatives:
    """Search every combination for one account, given as one row of raw columns.

    A flag of the request itself, such as a large raise, holds whatever changes here. A person has
    to look at such a case anyway, so nothing can be found for it.
    """
    end = clock() + seconds
    payment, bill, bill_before, months_late = read_latest(raw)
    payments = payments_to_try(payment, bill, bill_before)
    smallest: dict[float, float] = {}  # For each delay, the smallest payment that is enough
    complete = True
    for months in np.arange(months_late, -1, -1):
        # The first payment is the present one, which changes nothing without another delay.
        for start in range(int(months == months_late), len(payments), _ROWS_AT_ONCE):
            if clock() >= end:
                complete = False
                break
            block = payments[start : start + _ROWS_AT_ONCE]
            approved = _approved(raw, bundle, request_flags, block, float(months))
            if approved.any():
                smallest[float(months)] = float(block[approved.argmax()])
                break
        if not complete:
            break
    options = [_Option(enough, months) for months, enough in smallest.items()]
    # Each one again and alone, as the service scores an application
    changes = tuple(
        _describe(option, payment, months_late)
        for option in _choose(options, payments, months_late)
        if _approved(raw, bundle, request_flags, np.array([option.payment]), option.months_late)[0]
    )
    if changes:
        return Alternatives(Outcome.FOUND, changes)
    return Alternatives(Outcome.NONE_FOUND if complete else Outcome.NONE_FOUND_IN_TIME)


def payments_to_try(payment: float, bill: float, bill_before: float) -> Floats:
    """Return the present payment and every larger one that makes sense, in steps of 100.

    Nobody pays more than was billed, or more than is still owed. The largest payment is in the
    list too, when it is no multiple of 100.
    """
    highest = min(bill_before, payment + bill)
    if highest <= payment:
        return np.array([payment])
    steps = np.arange(np.floor(payment / STEP) + 1, np.floor(highest / STEP) + 1) * STEP
    return np.unique(np.concatenate([[payment], steps, [highest]]))


def _approved(
    raw: pd.DataFrame, bundle: Scorer, request_flags: Flags, payments: Floats, months: float
) -> npt.NDArray[np.bool_]:
    """Ask the bundle and the policy, exactly as for an application."""
    changed = with_other_latest_month(raw, payments, np.full(len(payments), months))
    probabilities, flags = bundle.score(changed)
    return np.array(
        [
            decide(float(probability), found | request_flags, bundle.policy) is Lane.AUTO_APPROVE
            for probability, found in zip(probabilities, flags, strict=True)
        ]
    )


def _choose(options: list[_Option], payments: Floats, months_late: float) -> list[_Option]:
    """Keep the smallest change of the payment, the smallest of the delay, and the best balance."""
    if not options:
        return []
    present, room = payments[0], max(payments[-1] - payments[0], 1.0)

    def balance(option: _Option) -> float:
        fewer = (months_late - option.months_late) / max(months_late, 1.0)
        return float((option.payment - present) / room + fewer)

    chosen = [
        min(options, key=lambda option: (option.payment, -option.months_late)),
        min(options, key=lambda option: (-option.months_late, option.payment)),
        min(options, key=lambda option: (balance(option), option.payment)),
    ]
    return list(dict.fromkeys(chosen))


def _describe(option: _Option, payment: float, months_late: float) -> Counterfactual:
    return Counterfactual(
        latest_payment=PaymentIncrease(from_=payment, to=option.payment)
        if option.payment > payment
        else None,
        months_late=DelayReduction(from_=months_late, to=option.months_late)
        if option.months_late < months_late
        else None,
    )
