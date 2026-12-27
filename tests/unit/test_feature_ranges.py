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
    "contract_type": "cash",
    "requested_amount": 1_000,
    "annuity": 100,
    "income": 1_000,
    "goods_price": 1_000,
    "years_employed": 5,
}


def find(**changes: Any) -> list[OutOfRange]:
    application = Application.model_validate(USUAL | changes)
    return find_out_of_range(to_raw_columns([application]), REGISTRY)


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"goods_price": None, "years_employed": None},
        {"years_employed": 0},
        {"years_employed": 60},
        {"annuity": 5_000},
        {"requested_amount": 10_000},
        {"contract_type": "revolving"},
    ],
)
def test_values_up_to_the_limits_are_allowed(changes: dict[str, Any]) -> None:
    assert find(**changes) == []


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"years_employed": 60.1}, OutOfRange("years_employed", ("years_employed",), 0, 60)),
        ({"annuity": 5_001}, OutOfRange("annuity_to_income", ("annuity", "income"), 0, 5)),
        (
            {"requested_amount": 10_001},
            OutOfRange("credit_to_goods_price", ("requested_amount", "goods_price"), 0, 10),
        ),
    ],
)
def test_value_past_a_limit_is_found_with_its_fields(
    changes: dict[str, Any], expected: OutOfRange
) -> None:
    assert find(**changes) == [expected]


def test_ratio_too_large_for_a_number_is_not_taken_for_a_missing_one() -> None:
    found = find(annuity=1e300, income=1e-300, requested_amount=1e-300, goods_price=1e-300)

    assert [problem.feature for problem in found] == ["annuity_to_income"]


def test_every_raw_column_has_its_field() -> None:
    raw = to_raw_columns([Application.model_validate(USUAL)])

    assert set(raw.columns) == set(FIELD_OF_COLUMN)
    assert set(FIELD_OF_COLUMN.values()) == set(Application.model_fields)
