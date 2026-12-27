"""The registry denies by default, and the builder gives every caller the same numbers."""

from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml

from glassbox.config import ConfigError, load_feature_registry
from glassbox.domain import Application
from glassbox.features import build_features, to_raw_columns

REGISTRY_FILE = Path(__file__).parents[2] / "configs/features.yaml"
REGISTRY = load_feature_registry(REGISTRY_FILE)
NAMES = [
    "credit_to_income",
    "annuity_to_income",
    "credit_to_goods_price",
    "years_employed",
    "contract_type",
]
ROW: dict[str, Any] = {
    "AMT_INCOME_TOTAL": 30_000,
    "AMT_CREDIT": 12_000,
    "AMT_ANNUITY": 1_500,
    "AMT_GOODS_PRICE": 10_000,
    "DAYS_EMPLOYED": -1_461,
    "NAME_CONTRACT_TYPE": "Cash loans",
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
    assert features.iloc[0].tolist() == [0.4, 0.05, 1.2, 4.0, "Cash loans"]


def test_gender_and_age_are_recorded_as_audit_only() -> None:
    audit_only = [name for name, c in REGISTRY.columns.items() if c.status == "audit_only"]

    assert audit_only == ["CODE_GENDER", "DAYS_BIRTH"]


@pytest.mark.parametrize("column", ["CODE_GENDER", "DAYS_BIRTH", "NAME_FAMILY_STATUS"])
def test_builder_refuses_a_column_that_is_not_allowed(column: str) -> None:
    with pytest.raises(ValueError, match=f"not allowed by the registry: {column}$"):
        build(ROW | {column: 1})


@pytest.mark.parametrize("column", ["CODE_GENDER", "DAYS_BIRTH", "NAME_FAMILY_STATUS"])
def test_registry_refuses_a_feature_from_a_column_that_is_not_allowed(
    tmp_path: Path, column: str
) -> None:
    path = write_registry(tmp_path, source=["AMT_CREDIT", column])

    with pytest.raises(ConfigError, match=f"uses {column}, which is not allowed"):
        load_feature_registry(path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"name": "years_employed"}, "duplicate feature names: years_employed"),
        ({"reason_group": "horoscope"}, "features.0.reason_group"),
        ({"monotone": 2}, "features.0.monotone"),
        ({"rationale": ""}, "features.0.rationale"),
        ({"typo": 1}, "features.0.typo"),
        ({"valid_range": [5, 0]}, "a float needs valid_range"),
        ({"valid_range": ["low", "high"]}, "a float needs valid_range"),
        ({"dtype": "category"}, "a category needs a valid_range"),
        ({"dtype": "category", "valid_range": ["a", "a"]}, "a category needs a valid_range"),
        ({"dtype": "category", "valid_range": ["a", "b"]}, "monotone must be 0"),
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
    with pytest.raises(ValueError, match="missing from the input: AMT_ANNUITY"):
        build({k: v for k, v in ROW.items() if k != "AMT_ANNUITY"})


@pytest.mark.parametrize(
    ("column", "value", "missing"),
    [
        ("AMT_INCOME_TOTAL", None, ["credit_to_income", "annuity_to_income"]),
        ("AMT_INCOME_TOTAL", 0, ["credit_to_income", "annuity_to_income"]),
        ("AMT_CREDIT", None, ["credit_to_income", "credit_to_goods_price"]),
        ("AMT_ANNUITY", None, ["annuity_to_income"]),
        ("AMT_GOODS_PRICE", None, ["credit_to_goods_price"]),
        ("DAYS_EMPLOYED", None, ["years_employed"]),
        ("DAYS_EMPLOYED", 365_243, ["years_employed"]),
        ("NAME_CONTRACT_TYPE", None, ["contract_type"]),
        ("NAME_CONTRACT_TYPE", "XNA", ["contract_type"]),
    ],
)
def test_missing_input_gives_exactly_the_missing_features(
    column: str, value: object, missing: list[str]
) -> None:
    features = build(ROW | {column: value})

    assert [name for name in NAMES if features[name].isna().item()] == missing


@pytest.mark.parametrize(
    ("column", "value"), [("AMT_CREDIT", "secret-1"), ("NAME_CONTRACT_TYPE", "secret-1")]
)
def test_unusable_value_is_reported_without_repeating_it(column: str, value: str) -> None:
    with pytest.raises(ValueError, match="the input has a value") as error:
        build(ROW | {column: value})

    assert "secret-1" not in str(error.value)


def test_application_gives_the_same_features_as_the_raw_row() -> None:
    application = Application.model_validate(
        {
            "contract_type": "cash",
            "requested_amount": 12_000,
            "annuity": 1_500,
            "income": 30_000,
            "goods_price": 10_000,
            "years_employed": 4,
        }
    )

    pd.testing.assert_frame_equal(
        build_features(to_raw_columns([application]), REGISTRY), build(ROW)
    )


def test_every_allowed_column_is_used() -> None:
    assert set(REGISTRY.allowed_columns) == {c for f in REGISTRY.features for c in f.source}
