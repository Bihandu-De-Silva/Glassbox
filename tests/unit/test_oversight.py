"""What counts as an override, and the figures about how people decide."""

from datetime import UTC, datetime
from itertools import product
from uuid import UUID

import pytest

from glassbox.domain import Lane, ReviewedCase, Verdict
from glassbox.policy import WARN_AFTER, confirmed_in_a_row, is_override, measure, measure_by

APPROVE, DECLINE = Verdict
PROPOSED, BORDERLINE = Lane.DECLINE_PROPOSED, Lane.BORDERLINE
CONFIRMED, OVERRIDDEN, NO_PROPOSAL = (PROPOSED, DECLINE), (PROPOSED, APPROVE), (BORDERLINE, DECLINE)


def make_case(
    lane: Lane = PROPOSED,
    verdict: Verdict = DECLINE,
    preliminary: Verdict | None = None,
    seconds: float = 60,
    officer: str = "anna",
) -> ReviewedCase:
    return ReviewedCase(
        decision_id=UUID(int=1),
        lane=lane,
        officer=officer,
        verdict=verdict,
        preliminary=preliminary,
        seconds=seconds,
        decided_at=datetime(2027, 1, 5, tzinfo=UTC),
    )


def test_an_override_goes_against_a_proposal() -> None:
    found = {
        (lane, verdict): is_override(lane, verdict) for lane, verdict in product(Lane, Verdict)
    }

    assert found.pop(OVERRIDDEN) is True
    assert found.pop(CONFIRMED) is False
    assert set(found.values()) == {None}


@pytest.mark.parametrize("confirmed", [0, 49, 50, 51])
def test_confirmations_are_counted_back_to_the_last_override(confirmed: int) -> None:
    newest_first = [CONFIRMED] * confirmed + [OVERRIDDEN] + [CONFIRMED] * 100

    assert confirmed_in_a_row(newest_first) == confirmed


def test_a_case_without_a_proposal_neither_counts_nor_ends_the_row() -> None:
    assert confirmed_in_a_row([CONFIRMED, NO_PROPOSAL, CONFIRMED]) == 2
    assert WARN_AFTER == 50


def test_the_figures_match_a_calculation_by_hand() -> None:
    """300 proposals of which 60 were overruled, and 200 borderline cases, 150 as first seen."""
    cases = [make_case(verdict=APPROVE, seconds=100)] * 60 + [make_case(seconds=20)] * 240
    cases += [make_case(BORDERLINE, APPROVE, APPROVE, 40)] * 150
    cases += [make_case(BORDERLINE, DECLINE, APPROVE, 40)] * 50

    found = measure(cases)

    assert (found.cases, found.proposals, found.first_views) == (500, 300, 200)
    assert found.override_rate == 0.2
    assert found.agreement == 0.75
    assert found.median_seconds == 40  # 240 times 20, then 200 times 40: the middle is a 40.


@pytest.mark.parametrize(("number", "shown"), [(199, False), (200, True)])
def test_few_cases_give_no_figure(number: int, shown: bool) -> None:
    proposals = measure([make_case()] * number)
    views = measure([make_case(BORDERLINE, DECLINE, DECLINE)] * number)

    assert (proposals.override_rate is not None) is shown
    assert (proposals.median_seconds is not None) is shown
    assert (views.agreement is not None) is shown
    # Many cases, but none with a proposal or a first view
    assert proposals.agreement is None
    assert views.override_rate is None
    assert proposals.cases == number


def test_figures_are_split_by_any_property() -> None:
    cases = [make_case(), make_case(BORDERLINE), make_case()]

    found = measure_by(cases, lambda case: case.lane)

    assert {lane: figures.cases for lane, figures in found.items()} == {PROPOSED: 2, BORDERLINE: 1}
    assert measure([]).cases == 0
