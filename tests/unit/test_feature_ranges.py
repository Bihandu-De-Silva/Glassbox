"""Values outside the ranges of the registry are found, and traced back to the fields."""

from pathlib import Path
from typing import Any

import pytest

from glassbox.config import load_feature_registry
from glassbox.domain import Application
from glassbox.features import OutOfRange, find_out_of_range, to_raw_columns
from glassbox.features.builder import FIELD_OF_COLUMN

REGISTRY = load_feature_registry(Path(__file__).parents[2] / "configs" / "features.yaml")
USUAL = {
    "requested_limit": 1_000,
    "current_limit": 1_000,
    "latest_bill": 100,
    "previous_bill": 100,
    "earlier_bill": 100,
    "latest_payment": 100,
    "previous_payment": 100,
    "months_late": 0,
    "months_late_before": 0,
}


def find(**changes: Any) -> list[OutOfRange]:
    application = Application.model_validate(USUAL | changes)
    return find_out_of_range(to_raw_columns([application]), REGISTRY)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"previous_bill": 0, "earlier_bill": -100},
        {"months_late": 9, "months_late_before": 9},
        {"latest_bill": 20_000, "earlier_bill": 0},
        {"latest_bill": -10_000},
        {"latest_payment": 49_900},
    ],
)
def test_values_up_to_the_limits_are_allowed(changes: dict[str, Any]) -> None:
    assert find(**changes) == []


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        (
            {"latest_bill": 20_001, "earlier_bill": 20_001},
            OutOfRange("limit_use", ("latest_bill", "current_limit"), -10, 20),
        ),
        (
            {"earlier_bill": 20_101},
            OutOfRange("bill_change", ("latest_bill", "earlier_bill", "current_limit"), -20, 20),
        ),
    ],
)
def test_value_past_a_limit_is_found_with_its_fields(
    changes: dict[str, Any], expected: OutOfRange
) -> None:
    assert find(**changes) == [expected]


def test_ratio_too_large_for_a_number_is_not_taken_for_a_missing_one() -> None:
    found = find(latest_bill=1e12, earlier_bill=1e12, current_limit=1e-300)

    assert [problem.feature for problem in found] == [
        "limit_use",
        "limit_use_before",
        "payment_to_limit",
    ]


def test_the_model_sees_every_field_except_the_request() -> None:
    raw = to_raw_columns([Application.model_validate(USUAL)])

    assert set(raw.columns) == set(FIELD_OF_COLUMN)
    assert set(FIELD_OF_COLUMN.values()) == set(Application.model_fields) - {"requested_limit"}
