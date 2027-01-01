"""From probability to lane: spec section 7.1."""

from glassbox.config import PolicySettings
from glassbox.domain import Application, Lane, ScoreFlag


def decide(probability: float, flags: frozenset[ScoreFlag], settings: PolicySettings) -> Lane:
    """Recommend a lane. Only a low risk without a flag is approved without a person.

    A high risk stays `DECLINE_PROPOSED` when it is also flagged, so that the reviewer sees both.
    """
    # Checked here too, because False counts as 0 in Python and would be approved.
    is_number = isinstance(probability, int | float) and not isinstance(probability, bool)
    if not (is_number and 0 <= probability <= 1):
        raise ValueError("probability must be a number from 0 to 1")

    if probability >= settings.t_high:
        return Lane.DECLINE_PROPOSED
    if probability >= settings.t_low or flags:
        return Lane.BORDERLINE
    return Lane.AUTO_APPROVE


def flag_request(
    application: Application, current_limit: float, settings: PolicySettings
) -> frozenset[ScoreFlag]:
    """Flag a request that the score says nothing about.

    The model sees how the account was used under its present limit. The data cannot show what
    would happen under a much higher one.
    """
    highest = current_limit * (1 + settings.max_auto_raise)
    if application.requested_limit > highest:
        return frozenset({ScoreFlag.LARGE_RAISE})
    return frozenset()
