"""The registry denies by default, and the builder gives every caller the same numbers."""

import math
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml

from glassbox.config import ConfigError, load_feature_registry
from glassbox.data.columns import BILLS, LABEL, PAYMENTS, STATUS
from glassbox.data.columns import NAMES as RAW_NAMES
from glassbox.domain import Application
from glassbox.features import (
    build_features,
    builder,
    check_features,
    learn_limits,
    to_raw_columns,
    winsorise,
)
from glassbox.validation import TableError

REGISTRY_FILE = Path(__file__).parents[2] / "configs/features.yaml"
REGISTRY = load_feature_registry(REGISTRY_FILE)
NOT_ALLOWED = ["ID", "SEX", "EDUCATION", "MARRIAGE", "AGE", LABEL]
NAMES = [
    "months_late",
    "months_late_before",
    "limit_use",
    "limit_use_before",
    "bill_change",
    "paid_share",
    "latest_paid_share",
    "payment_to_limit",
]
OF_THE_LIMIT = ["limit_use", "limit_use_before", "bill_change", "payment_to_limit"]
ROW: dict[str, Any] = {
    "LIMIT_BAL": 50_000,
    "PAY_0": 2,
    "PAY_2": -1,
    "BILL_AMT1": 20_000,
    "BILL_AMT2": 18_000,
    "BILL_AMT3": 15_000,
    "PAY_AMT1": 0,
    "PAY_AMT2": 3_300,
}


def build(*rows: dict[str, Any]) -> pd.DataFrame:
    return build_features(pd.DataFrame(list(rows)), REGISTRY)


def write_registry(tmp_path: Path, **feature: Any) -> Path:
    """The committed registry with some keys of its first feature changed."""
    content = yaml.safe_load(REGISTRY_FILE.read_text(encoding="utf-8"))
    content["features"][0] |= feature
    path = tmp_path / "features.yaml"
    path.write_text(yaml.safe_dump(content), encoding="utf-8")
    return path


def test_features_have_the_expected_values_and_order() -> None:
    features = build(ROW)

    assert list(features.columns) == NAMES
    assert features.iloc[0].tolist() == pytest.approx([2, 0, 0.4, 0.36, 0.1, 0.1, 0, 0.066])


def test_gender_and_age_are_recorded_as_audit_only() -> None:
    audit_only = [name for name, c in REGISTRY.columns.items() if c.status == "audit_only"]

    assert audit_only == ["SEX", "AGE"]


@pytest.mark.parametrize("column", [*NOT_ALLOWED, "SHOE_SIZE"])
def test_builder_refuses_a_column_that_is_not_allowed(column: str) -> None:
    with pytest.raises(ValueError, match=f"not allowed by the registry: {column}$"):
        build(ROW | {column: 1})


@pytest.mark.parametrize("column", [*NOT_ALLOWED, "SHOE_SIZE"])
def test_registry_refuses_a_feature_from_a_column_that_is_not_allowed(
    tmp_path: Path, column: str
) -> None:
    path = write_registry(tmp_path, source=["BILL_AMT1", column])

    with pytest.raises(ConfigError, match=f"uses {column}, which is not allowed"):
        load_feature_registry(path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"name": "limit_use"}, "duplicate feature names: limit_use"),
        ({"reason_group": "horoscope"}, "features.0.reason_group"),
        ({"monotone": 2}, "features.0.monotone"),
        ({"rationale": ""}, "features.0.rationale"),
        ({"typo": 1}, "features.0.typo"),
        ({"valid_range": [5, 0]}, "a float needs valid_range"),
        ({"valid_range": ["low", "high"]}, "a float needs valid_range"),
        ({"dtype": "category"}, "a category needs a valid_range"),
        ({"dtype": "category", "valid_range": ["a", "a"]}, "a category needs a valid_range"),
        ({"dtype": "category", "valid_range": ["a", "b"]}, "monotone must be 0"),
        (
            {"dtype": "category", "valid_range": ["a", "b"], "monotone": 0, "winsorise": True},
            "winsorise must be false",
        ),
    ],
)
def test_registry_mistake_is_rejected(tmp_path: Path, change: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_feature_registry(write_registry(tmp_path, **change))


def test_builder_refuses_a_feature_it_cannot_calculate(tmp_path: Path) -> None:
    registry = load_feature_registry(write_registry(tmp_path, name="shoe_size"))

    with pytest.raises(ValueError, match="without a formula: shoe_size"):
        build_features(pd.DataFrame([ROW]), registry)


def test_builder_names_an_absent_column() -> None:
    with pytest.raises(ValueError, match="missing from the input: PAY_AMT2"):
        build({k: v for k, v in ROW.items() if k != "PAY_AMT2"})


@pytest.mark.parametrize(
    ("column", "value", "missing"),
    [
        ("LIMIT_BAL", None, OF_THE_LIMIT),
        ("LIMIT_BAL", 0, OF_THE_LIMIT),
        ("PAY_0", None, ["months_late"]),
        ("PAY_2", None, ["months_late_before"]),
        ("BILL_AMT1", None, ["limit_use", "bill_change"]),
        ("BILL_AMT2", None, ["limit_use_before", "paid_share", "latest_paid_share"]),
        ("BILL_AMT2", 0, ["latest_paid_share"]),
        ("BILL_AMT3", None, ["bill_change", "paid_share"]),
        ("PAY_AMT1", None, ["paid_share", "latest_paid_share", "payment_to_limit"]),
        ("PAY_AMT2", None, ["paid_share", "payment_to_limit"]),
    ],
)
def test_missing_input_gives_exactly_the_missing_features(
    column: str, value: object, missing: list[str]
) -> None:
    features = build(ROW | {column: value})

    assert [name for name in NAMES if features[name].isna().item()] == missing


@pytest.mark.parametrize("code", [-2, -1, 0])
def test_a_code_that_is_not_a_delay_never_counts_as_months(code: int) -> None:
    assert build(ROW | {"PAY_0": code})["months_late"].item() == 0


@pytest.mark.parametrize(
    ("changes", "share"),
    [
        ({"PAY_AMT1": 40_000}, 1),  # More than the bills
        ({"BILL_AMT2": -500, "BILL_AMT3": 6_600}, 0.5),  # A credit balance is not a bill.
        ({"BILL_AMT2": 0, "BILL_AMT3": -500}, None),  # Nothing to pay
    ],
)
def test_share_that_was_paid(changes: dict[str, int], share: float | None) -> None:
    built = build(ROW | changes)["paid_share"].item()

    assert pd.isna(built) if share is None else built == share


def test_unusable_value_is_reported_without_repeating_it() -> None:
    with pytest.raises(ValueError, match="the input has a value") as error:
        build(ROW | {"BILL_AMT1": "secret-1"})

    assert "secret-1" not in str(error.value)


def test_a_category_is_coded_the_same_for_one_row_and_a_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No registered feature is a category so far.
    change = {"name": "status", "dtype": "category", "valid_range": ["late", "ok"], "monotone": 0}
    registry = load_feature_registry(write_registry(tmp_path, **change))
    codes = {2: "late", -1: "ok", 5: "secret-1"}
    monkeypatch.setitem(builder._FORMULAS, "status", lambda raw: raw["PAY_0"].map(codes))
    rows = pd.DataFrame([ROW, ROW | {"PAY_0": -1}])

    batch = build_features(rows, registry)["status"]

    assert batch.tolist() == ["late", "ok"]
    pd.testing.assert_series_equal(build_features(rows.tail(1), registry)["status"], batch.tail(1))
    with pytest.raises(ValueError, match="not in valid_range") as error:
        build_features(pd.DataFrame([ROW | {"PAY_0": 5}]), registry)
    assert "secret-1" not in str(error.value)


def test_application_gives_the_same_features_as_the_raw_row() -> None:
    application = Application.model_validate(
        {
            "requested_limit": 60_000,
            "current_limit": 50_000,
            "latest_bill": 20_000,
            "previous_bill": 18_000,
            "earlier_bill": 15_000,
            "latest_payment": 0,
            "previous_payment": 3_300,
            "months_late": 2,
            "months_late_before": 0,
        }
    )
    raw = to_raw_columns([application])

    assert raw.iloc[0].to_dict() == ROW
    pd.testing.assert_frame_equal(build_features(raw, REGISTRY), build(ROW))


def test_every_column_of_the_raw_file_has_one_status() -> None:
    # In the same order, so that the two lists are easy to compare
    assert list(REGISTRY.columns) == list(RAW_NAMES.values())
    assert [
        name for name in REGISTRY.columns if name not in REGISTRY.allowed_columns
    ] == NOT_ALLOWED


def test_only_older_months_are_allowed_but_not_used_yet() -> None:
    used = {column for feature in REGISTRY.features for column in feature.source}

    assert set(REGISTRY.allowed_columns) - used == {*STATUS[2:], *BILLS[3:], *PAYMENTS[2:]}


def test_the_model_stays_small_enough_to_explain() -> None:
    assert len(REGISTRY.features) <= 40


def test_the_limit_is_only_a_yardstick() -> None:
    # A higher limit goes with fewer defaults, because the bank gave it to people it trusted.
    for feature in REGISTRY.features:
        assert feature.source != ("LIMIT_BAL",), feature.name


# Extreme values


def test_values_beyond_a_limit_are_cut_and_missing_ones_stay() -> None:
    limits = {name: (-0.5, 0.5) for name in REGISTRY.winsorised}
    rows = [ROW | {"BILL_AMT1": bill} for bill in (-90_000, 20_000, 90_000, None)]

    features = build_features(pd.DataFrame(rows), REGISTRY, limits)

    assert features["limit_use"].tolist() == pytest.approx([-0.5, 0.4, 0.5, math.nan], nan_ok=True)
    assert features["months_late"].tolist() == [2, 2, 2, 2]  # Not winsorised


def test_limits_are_learned_for_the_registered_features_only() -> None:
    rows = [ROW | {"BILL_AMT1": 100 * n} for n in range(1_001)]

    limits = learn_limits(build(*rows), REGISTRY)

    assert set(limits) == set(REGISTRY.winsorised) == set(OF_THE_LIMIT)
    assert limits["limit_use"] == pytest.approx((0.01, 1.99))


def test_limits_of_another_registry_are_refused() -> None:
    limits = {name: (0.0, 1.0) for name in [*REGISTRY.winsorised, "shoe_size"]}
    del limits["limit_use"]

    with pytest.raises(ValueError, match="disagree about: limit_use, shoe_size"):
        winsorise(build(ROW), REGISTRY, limits)


def test_limits_cannot_be_learned_from_nothing() -> None:
    with pytest.raises(ValueError, match="limit_use: every training row is missing"):
        learn_limits(build(ROW | {"BILL_AMT1": None}), REGISTRY)


# The second schema


def test_output_outside_its_range_is_reported_without_the_value() -> None:
    features = build(ROW, *[ROW | {"BILL_AMT1": 4_711_471}] * 2)

    with pytest.raises(TableError) as error:
        check_features(features, REGISTRY, "features")

    assert error.value.problems == [
        "limit_use: must be from -10 to 20 (2 rows)",
        "bill_change: must be from -20 to 20 (2 rows)",
    ]
    assert "94.2" not in str(error.value)


def test_missing_features_pass_and_another_order_does_not() -> None:
    features = build(ROW | {"LIMIT_BAL": None})
    check_features(features, REGISTRY, "features")

    with pytest.raises(TableError):
        check_features(features[NAMES[::-1]], REGISTRY, "features")
