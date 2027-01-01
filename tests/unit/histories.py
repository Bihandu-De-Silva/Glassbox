"""Account histories for the tests."""

from collections.abc import Sequence

from glassbox.domain import AccountHistory, Month


def make_history(
    *,
    current_limit: float,
    bills: Sequence[float],
    payments: Sequence[float],
    months_late: Sequence[float],
) -> AccountHistory:
    """Each list starts with the latest month."""
    return AccountHistory(
        current_limit=float(current_limit),
        months=tuple(
            Month(bill=float(bill), payment=float(payment), months_late=float(late))
            for bill, payment, late in zip(bills, payments, months_late, strict=True)
        ),
    )
