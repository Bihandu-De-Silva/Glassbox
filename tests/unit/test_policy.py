"""Low risk may be approved, everything else goes to a person, and no lane declines."""

import math
from pathlib import Path

import pytest

from glassbox.config import load_policy_settings
from glassbox.domain import Application, Lane, ScoreFlag
from glassbox.policy import decide, flag_request

POLICY = load_policy_settings(Path(__file__).parents[2] / "configs/policy.yaml")
T_LOW, T_HIGH = POLICY.t_low, POLICY.t_high
NO_FLAGS: frozenset[ScoreFlag] = frozenset()


@pytest.mark.parametrize(
    ("probability", "lane"),
    [
        (0, Lane.AUTO_APPROVE),
        (math.nextafter(T_LOW, 0), Lane.AUTO_APPROVE),
        (T_LOW, Lane.BORDERLINE),
        (math.nextafter(T_LOW, 1), Lane.BORDERLINE),
        (math.nextafter(T_HIGH, 0), Lane.BORDERLINE),
        (T_HIGH, Lane.DECLINE_PROPOSED),
        (math.nextafter(T_HIGH, 1), Lane.DECLINE_PROPOSED),
        (1, Lane.DECLINE_PROPOSED),
    ],
)
def test_lane_changes_exactly_at_each_threshold(probability: float, lane: Lane) -> None:
    assert decide(probability, NO_FLAGS, POLICY) is lane


@pytest.mark.parametrize("flag", ScoreFlag)
@pytest.mark.parametrize(
    ("probability", "lane"),
    [
        (0, Lane.BORDERLINE),
        (math.nextafter(T_LOW, 0), Lane.BORDERLINE),
        (T_LOW, Lane.BORDERLINE),
        (math.nextafter(T_HIGH, 0), Lane.BORDERLINE),
        (T_HIGH, Lane.DECLINE_PROPOSED),
        (1, Lane.DECLINE_PROPOSED),
    ],
)
def test_flag_stops_approval_but_does_not_hide_high_risk(
    probability: float, lane: Lane, flag: ScoreFlag
) -> None:
    assert decide(probability, frozenset({flag}), POLICY) is lane


def test_thresholds_come_from_the_settings() -> None:
    stricter = POLICY.model_copy(update={"t_low": 0.05})

    assert decide(0.1, NO_FLAGS, POLICY) is Lane.AUTO_APPROVE
    assert decide(0.1, NO_FLAGS, stricter) is Lane.BORDERLINE


@pytest.mark.parametrize(
    "probability",
    [None, math.nan, math.inf, -math.inf, -0.01, 1.01, "0.1", False, True],
)
def test_missing_or_invalid_probability_never_gives_a_lane(probability: object) -> None:
    with pytest.raises(ValueError, match="probability must be a number from 0 to 1"):
        decide(probability, NO_FLAGS, POLICY)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("requested", "flags"),
    [(500, set()), (1_500, set()), (math.nextafter(1_500, 2_000), {ScoreFlag.LARGE_RAISE})],
)
def test_only_a_request_far_above_the_present_limit_is_flagged(
    requested: float, flags: set[ScoreFlag]
) -> None:
    history = dict.fromkeys(Application.model_fields, 0)
    application = Application.model_validate(
        history | {"current_limit": 1_000, "requested_limit": requested}
    )

    assert POLICY.max_auto_raise == 0.5
    assert flag_request(application, POLICY) == flags
