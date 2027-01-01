"""What the published policy numbers say about the cases on the `policy` split."""

import pytest
from training import small_candidate

from glassbox.domain import Lane
from glassbox.pipeline import MARGINS, Candidate


@pytest.fixture
def candidate() -> Candidate:
    return small_candidate()


def test_every_case_has_one_lane_and_the_middle_holds_what_people_can_review(
    candidate: Candidate,
) -> None:
    lanes = candidate.lanes

    assert set(lanes) == set(Lane)
    assert sum(lane.rows for lane in lanes.values()) == len(candidate.data.rows("policy")[0])
    flagged = sum(bool(flags) for flags in candidate.flags) / len(candidate.flags)
    assert 0.10 <= lanes[Lane.BORDERLINE].share <= 0.11 + flagged
    approved, declined = lanes[Lane.AUTO_APPROVE], lanes[Lane.DECLINE_PROPOSED]
    assert approved.default_rate is not None
    assert declined.default_rate is not None
    assert approved.default_rate.high < declined.default_rate.low


def test_a_higher_margin_or_a_lower_loss_approves_more(candidate: Candidate) -> None:
    approved = {
        (row["margin"], row["loss_given_default"]): row["shares"]["auto_approve"]
        for row in candidate.sensitivity
    }
    chosen = candidate.configuration.assumptions

    assert approved[chosen.margin, chosen.loss_given_default] == (
        candidate.lanes[Lane.AUTO_APPROVE].share
    )
    for (margin, loss), share in approved.items():
        for other in MARGINS:
            assert other <= margin or approved.get((other, loss), 1) >= share
        assert all(share >= found for (m, x), found in approved.items() if m == margin and x > loss)
