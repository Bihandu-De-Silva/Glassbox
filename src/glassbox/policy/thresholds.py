"""Derive the thresholds from the assumptions and the scores of one split: spec section 7.1."""

import hashlib
import json
import math
from collections.abc import Sequence

from glassbox.config import PolicyAssumptions, PolicySettings
from glassbox.config.policy import Derivation

_DIGITS = 10_000  # Thresholds have four decimals, so that people can read and repeat them.


def derive_policy(
    probabilities: Sequence[float], assumptions: PolicyAssumptions, split: str
) -> PolicySettings:
    """Widen the band around break-even evenly until it holds the share that people can review."""
    if not probabilities:
        raise ValueError("thresholds need at least one score")
    middle, wanted = assumptions.break_even, assumptions.borderline_share
    distances = sorted(abs(probability - middle) for probability in probabilities)
    width = distances[math.ceil(wanted * len(distances)) - 1]
    # Rounded outwards, so that the band never holds less than what was asked for
    t_low = math.floor((middle - width) * _DIGITS) / _DIGITS
    t_high = (math.floor((middle + width) * _DIGITS) + 1) / _DIGITS
    if t_low <= 0 or t_high >= 1:
        raise ValueError(
            f"borderline_share: no band around break-even ({middle:.3f}) holds {wanted:.0%} of "
            f"the cases and still leaves some on both sides"
        )
    between = sum(t_low <= probability < t_high for probability in probabilities)
    content = assumptions.model_dump() | {"t_low": t_low, "t_high": t_high}
    return PolicySettings(
        # From the content, so that no threshold can change under the same version
        version=hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:12],
        **content,
        derivation=Derivation(
            split=split,
            rows=len(probabilities),
            share_between=round(between / len(probabilities), 4),
        ),
    )
