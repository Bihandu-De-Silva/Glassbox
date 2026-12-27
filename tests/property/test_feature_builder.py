"""Whatever valid input arrives, the builder answers, and a row never depends on its neighbours."""

import math
from pathlib import Path

import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from glassbox.config import load_feature_registry
from glassbox.domain import Application, ContractType
from glassbox.features import build_features, to_raw_columns

REGISTRY = load_feature_registry(Path(__file__).parents[2] / "configs/features.yaml")

amounts = st.floats(min_value=0, allow_infinity=False)
raw_rows = st.fixed_dictionaries(
    {
        "AMT_INCOME_TOTAL": st.none() | amounts,
        "AMT_CREDIT": st.none() | amounts,
        "AMT_ANNUITY": st.none() | amounts,
        "AMT_GOODS_PRICE": st.none() | amounts,
        "DAYS_EMPLOYED": st.none() | st.integers(-25_000, 0) | st.just(365_243),
        "NAME_CONTRACT_TYPE": st.sampled_from([None, "XNA", "Cash loans", "Revolving loans"]),
    }
)
positive = st.floats(min_value=0, exclude_min=True, allow_infinity=False)
applications = st.builds(
    Application,
    contract_type=st.sampled_from(ContractType),
    requested_amount=positive,
    annuity=positive,
    income=positive,
    goods_price=st.none() | positive,
    years_employed=st.none() | st.floats(0, 60),
)

# One example builds up to 12 tables, each a few milliseconds of pandas overhead. On a busy machine
# that passes the default deadline of 200 ms, which says nothing about the builder.
no_deadline = settings(deadline=None)


def check(raw: pd.DataFrame) -> None:
    features = build_features(raw, REGISTRY)

    assert list(features.columns) == [feature.name for feature in REGISTRY.features]
    assert len(features) == len(raw)
    for name in features.select_dtypes("number"):
        assert not any(math.isinf(value) or value < 0 for value in features[name])
    for position in range(len(raw)):
        alone = build_features(raw.iloc[[position]], REGISTRY)
        pd.testing.assert_frame_equal(alone, features.iloc[[position]], check_exact=True)


@no_deadline
@given(st.lists(raw_rows, min_size=1, max_size=5))
def test_raw_rows(rows: list[dict[str, object]]) -> None:
    check(pd.DataFrame(rows))
    # Built from its own input, a row may arrive with other column types than in a batch.
    alone = pd.concat([build_features(pd.DataFrame([row]), REGISTRY) for row in rows])
    together = build_features(pd.DataFrame(rows), REGISTRY)
    pd.testing.assert_frame_equal(alone.reset_index(drop=True), together, check_exact=True)


@no_deadline
@given(st.lists(applications, min_size=1, max_size=5))
def test_applications(batch: list[Application]) -> None:
    check(to_raw_columns(batch))
