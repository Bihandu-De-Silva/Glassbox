"""Whatever valid input arrives, the builder answers, and a row never depends on its neighbours."""

import math
from pathlib import Path

import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st

from glassbox.config import load_feature_registry
from glassbox.domain import Application
from glassbox.domain.application import LARGEST
from glassbox.features import build_features, to_raw_columns

REGISTRY = load_feature_registry(Path(__file__).parents[2] / "configs/features.yaml")

amounts = st.floats(min_value=0, allow_infinity=False)
bills = st.floats(allow_infinity=False, allow_nan=False)
statuses = st.integers(-2, 9)
raw_rows = st.fixed_dictionaries(
    {
        "LIMIT_BAL": st.none() | amounts,
        "PAY_0": st.none() | statuses,
        "PAY_2": st.none() | statuses,
        "BILL_AMT1": st.none() | bills,
        "BILL_AMT2": st.none() | bills,
        "BILL_AMT3": st.none() | bills,
        "PAY_AMT1": st.none() | amounts,
        "PAY_AMT2": st.none() | amounts,
    }
)
limits = st.floats(0, LARGEST, exclude_min=True)
stated_bills = st.floats(-LARGEST, LARGEST)
stated_payments = st.floats(0, LARGEST)
months = st.integers(0, 9).map(float)
applications = st.builds(
    Application,
    requested_limit=limits,
    current_limit=limits,
    latest_bill=stated_bills,
    previous_bill=stated_bills,
    earlier_bill=stated_bills,
    latest_payment=stated_payments,
    previous_payment=stated_payments,
    months_late=months,
    months_late_before=months,
)

# One example builds up to 12 tables, each a few milliseconds of pandas overhead. On a busy machine
# that passes the default deadline of 200 ms, which says nothing about the builder.
no_deadline = settings(deadline=None)


def check(raw: pd.DataFrame) -> None:
    features = build_features(raw, REGISTRY)

    assert list(features.columns) == [feature.name for feature in REGISTRY.features]
    assert len(features) == len(raw)
    for name in features.select_dtypes("number"):
        assert not any(math.isinf(value) for value in features[name])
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
