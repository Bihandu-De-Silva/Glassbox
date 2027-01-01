"""Measure whether human review is real, and not only a click: spec section 7.2.

An override is defined here and nowhere else: a person decides against the proposal of the system.
Only the lane "decline proposed" contains a proposal, so a borderline case can neither be an
override nor a confirmation. There, the first view and the final decision are compared.
"""

from collections.abc import Callable, Iterable, Sequence
from statistics import median

from glassbox.domain import MIN_ROWS, Lane, ReviewedCase, ReviewFigures, Verdict

WARN_AFTER = 50  # Confirmations in a row, by one officer


def is_override(lane: Lane, verdict: Verdict) -> bool | None:
    """Say whether somebody went against the proposal, or None if there was none."""
    if lane is not Lane.DECLINE_PROPOSED:
        return None
    return verdict is Verdict.APPROVE


def confirmed_in_a_row(newest_first: Iterable[tuple[Lane, Verdict]]) -> int:
    """Count the confirmations of one officer since the last override.

    Cases without a proposal neither count nor end the row.
    """
    count = 0
    for lane, verdict in newest_first:
        override = is_override(lane, verdict)
        if override:
            break
        if override is False:
            count += 1
    return count


def measure(cases: Sequence[ReviewedCase]) -> ReviewFigures:
    """Summarise decisions. A figure that rests on fewer than 200 cases is left out."""
    overrides = [
        found for case in cases if (found := is_override(case.lane, case.verdict)) is not None
    ]
    agreed = [case.preliminary is case.verdict for case in cases if case.preliminary is not None]
    return ReviewFigures(
        cases=len(cases),
        proposals=len(overrides),
        override_rate=_share(overrides),
        median_seconds=median(case.seconds for case in cases) if len(cases) >= MIN_ROWS else None,
        first_views=len(agreed),
        agreement=_share(agreed),
    )


def measure_by[K](
    cases: Iterable[ReviewedCase], key: Callable[[ReviewedCase], K]
) -> dict[K, ReviewFigures]:
    """Summarise each group of decisions by itself."""
    groups: dict[K, list[ReviewedCase]] = {}
    for case in cases:
        groups.setdefault(key(case), []).append(case)
    return {name: measure(group) for name, group in groups.items()}


def _share(found: Sequence[bool]) -> float | None:
    return sum(found) / len(found) if len(found) >= MIN_ROWS else None
