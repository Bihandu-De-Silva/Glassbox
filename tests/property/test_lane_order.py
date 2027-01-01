"""More risk or a new flag never leads to a better lane, whatever the thresholds are."""

from hypothesis import given
from hypothesis import strategies as st
from policies import POLICY

from glassbox.config import PolicySettings
from glassbox.domain import Lane, ScoreFlag
from glassbox.policy import decide

BEST_TO_WORST = [Lane.AUTO_APPROVE, Lane.BORDERLINE, Lane.DECLINE_PROPOSED]
BREAK_EVEN = 0.10 / (0.10 + 0.45)

policies = st.builds(
    PolicySettings,
    version=st.just("test"),
    margin=st.just(0.10),
    loss_given_default=st.just(0.45),
    t_low=st.floats(0, BREAK_EVEN, exclude_min=True),
    t_high=st.floats(BREAK_EVEN, 1, exclude_max=True),
    borderline_share=st.just(0.1),
    derivation=st.just(POLICY.derivation),
    max_auto_raise=st.floats(0, 10),
)
probabilities = st.floats(0, 1)
flag_sets = st.frozensets(st.sampled_from(ScoreFlag))


def rank(probability: float, flags: frozenset[ScoreFlag], policy: PolicySettings) -> int:
    return BEST_TO_WORST.index(decide(probability, flags, policy))


@given(probabilities, probabilities, flag_sets, policies)
def test_higher_probability_never_gives_a_better_lane(
    one: float, other: float, flags: frozenset[ScoreFlag], policy: PolicySettings
) -> None:
    low, high = sorted((one, other))
    assert rank(low, flags, policy) <= rank(high, flags, policy)


@given(probabilities, flag_sets, flag_sets, policies)
def test_additional_flag_never_gives_a_better_lane(
    probability: float,
    flags: frozenset[ScoreFlag],
    more: frozenset[ScoreFlag],
    policy: PolicySettings,
) -> None:
    assert rank(probability, flags, policy) <= rank(probability, flags | more, policy)
