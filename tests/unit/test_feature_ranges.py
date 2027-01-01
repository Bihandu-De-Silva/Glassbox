"""Values outside the ranges of the registry are found."""

from pathlib import Path

import pytest
from histories import make_history

from glassbox.config import load_feature_registry
from glassbox.features import OutOfRange, find_out_of_range, to_raw_columns

REGISTRY = load_feature_registry(Path(__file__).parents[2] / "configs" / "features.yaml")


def find(
    bills: dict[int, float] | None = None,
    payments: dict[int, float] | None = None,
    late: dict[int, float] | None = None,
    limit: float = 1_000,
) -> list[OutOfRange]:
    """Check an ordinary account, with some months changed. Month 0 is the latest one."""
    history = make_history(
        current_limit=limit,
        bills=[(bills or {}).get(month, 100) for month in range(6)],
        payments=[(payments or {}).get(month, 100) for month in range(6)],
        months_late=[(late or {}).get(month, 0) for month in range(6)],
    )
    return find_out_of_range(to_raw_columns([history]), REGISTRY)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"bills": {1: 0, 2: -100}},
        {"bills": dict.fromkeys(range(6), 0)},
        {"late": dict.fromkeys(range(6), 9)},
        {"bills": {0: 20_000, 2: 0, 5: 0}},
        {"bills": {0: -10_000}},
        {"payments": {0: 49_500}},
    ],
)
def test_values_up_to_the_limits_are_allowed(changes: dict[str, dict[int, float]]) -> None:
    assert find(**changes) == []  # type: ignore[arg-type]


def test_values_past_a_limit_are_found() -> None:
    assert find(bills={0: 20_001, 2: 20_001, 5: 20_001}) == [OutOfRange("limit_use", -10, 20)]
    assert find(bills={2: 20_101}) == [OutOfRange("bill_change", -20, 20)]
    assert find(payments={5: 49_600}) == [OutOfRange("payment_to_limit_six_months", 0, 50)]


def test_ratio_too_large_for_a_number_is_not_taken_for_a_missing_one() -> None:
    found = find(bills={0: 1e12, 2: 1e12, 5: 1e12}, limit=1e-300)

    assert [problem.feature for problem in found] == [
        "limit_use",
        "limit_use_before",
        "payment_to_limit",
        "average_limit_use",
        "payment_to_limit_six_months",
    ]
