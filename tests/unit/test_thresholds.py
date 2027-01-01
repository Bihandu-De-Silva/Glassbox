"""The thresholds follow from the assumptions and the scores, and can be derived again."""

import random

import pytest

from glassbox.config import PolicyAssumptions
from glassbox.policy import derive_policy

ASSUMPTIONS = PolicyAssumptions(
    margin=0.10, loss_given_default=0.45, borderline_share=0.10, max_auto_raise=0.5
)
RANDOM = random.Random(0)  # noqa: S311 - nothing secret
SCORES = [RANDOM.betavariate(1.2, 4) for _ in range(3_000)]


@pytest.mark.parametrize("share", [0.01, 0.1, 0.25])
def test_the_band_holds_the_share_that_people_can_review(share: float) -> None:
    policy = derive_policy(
        SCORES, ASSUMPTIONS.model_copy(update={"borderline_share": share}), "policy"
    )

    between = sum(policy.t_low <= score < policy.t_high for score in SCORES) / len(SCORES)
    assert share <= between < share + 0.005
    assert policy.derivation.share_between == pytest.approx(between, abs=5e-5)
    assert (policy.t_low + policy.t_high) / 2 == pytest.approx(policy.break_even, abs=1e-4)


def test_the_same_scores_give_the_same_policy_in_any_order() -> None:
    assert derive_policy(SCORES, ASSUMPTIONS, "policy") == derive_policy(
        SCORES[::-1], ASSUMPTIONS, "policy"
    )


@pytest.mark.parametrize("share", [0.95, 1.0])
def test_an_impossible_share_gives_a_clear_error(share: float) -> None:
    # Built without the check of the file, which refuses 100% before this code runs
    greedy = ASSUMPTIONS.model_copy(update={"borderline_share": share})

    with pytest.raises(ValueError, match=f"no band around break-even .* holds {share:.0%}"):
        derive_policy(SCORES, greedy, "policy")


def test_every_change_of_a_threshold_or_an_assumption_changes_the_version() -> None:
    versions = {
        derive_policy(SCORES, ASSUMPTIONS.model_copy(update=change), "policy").version
        for change in (
            {},
            {"margin": 0.11},
            {"loss_given_default": 0.5},
            {"borderline_share": 0.2},
            {"max_auto_raise": 0.6},
        )
    }
    shifted = derive_policy([score * 0.9 for score in SCORES], ASSUMPTIONS, "policy")

    assert len(versions | {shifted.version}) == 6


def test_no_scores_give_no_thresholds() -> None:
    with pytest.raises(ValueError, match="at least one score"):
        derive_policy([], ASSUMPTIONS, "policy")
