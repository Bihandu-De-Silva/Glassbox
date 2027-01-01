"""The metrics of groups, against examples calculated by hand and against Fairlearn."""

from collections.abc import Sequence

import numpy as np
import pandas as pd
import pytest
from fairlearn.metrics import MetricFrame, selection_rate

from glassbox.domain import (
    MIN_DEFAULTS,
    MIN_ROWS,
    Attribute,
    Comparison,
    GroupMeasurement,
    GroupMetric,
    Lane,
)
from glassbox.fairness.groups import name_groups, names_of
from glassbox.fairness.metrics import Origin, Predictions, measure_groups

ORIGIN = Origin(model_sha256="0" * 64, source="synthetic", measured_on="policy")


def people(sex: int, age: int, *, repaid: Sequence[int], defaulted: Sequence[int]) -> pd.DataFrame:
    """Each pair says how many are approved, at a risk of 10%, and how many are not, at 50%."""
    parts = [
        pd.DataFrame({"SEX": sex, "AGE": age, "bad": bad, "p": p}, index=range(count))
        for bad, counts in ((0, repaid), (1, defaulted))
        for p, count in zip((0.1, 0.5), counts, strict=True)
    ]
    return pd.concat(parts)


def measure(*parts: pd.DataFrame) -> GroupMeasurement:
    table = pd.concat(parts, ignore_index=True)
    lanes = [Lane.AUTO_APPROVE if p < 0.18 else Lane.DECLINE_PROPOSED for p in table["p"]]
    predictions = Predictions(table["bad"].to_numpy(), table["p"].to_numpy(), lanes, 0.18)
    groups = name_groups(table["SEX"], table["AGE"]).assign(oldest=table["AGE"] >= 60)
    return measure_groups(predictions, groups, ORIGIN, seed=0).result


def value(comparison: Comparison, group: str, metric: GroupMetric) -> float:
    metrics = next(one for one in comparison.groups if one.name == group).metrics
    assert metrics is not None
    return metrics[metric].value


def test_every_metric_matches_a_calculation_by_hand() -> None:
    men = people(1, 35, repaid=(240, 60), defaulted=(20, 80))  # 400 men
    women = people(2, 35, repaid=(150, 150), defaulted=(50, 50))  # 400 women

    found = measure(men, women).comparison(Attribute.GENDER)

    expected = {
        GroupMetric.APPROVAL_AMONG_REPAID: (240 / 300, 150 / 300),
        GroupMetric.APPROVAL_RATE: (260 / 400, 200 / 400),
        GroupMetric.DEFAULT_RATE_AMONG_APPROVED: (20 / 260, 50 / 200),
        GroupMetric.REVIEW_SHARE: (140 / 400, 200 / 400),
        # The average prediction minus the share of a quarter that defaulted
        GroupMetric.CALIBRATION_GAP: ((26 + 70) / 400 - 0.25, (20 + 100) / 400 - 0.25),
    }
    assert set(expected) == set(GroupMetric)
    for metric, (of_men, of_women) in expected.items():
        assert value(found, "men", metric) == pytest.approx(of_men)
        assert value(found, "women", metric) == pytest.approx(of_women)
        difference = found.differences[metric]
        assert difference.difference.value == pytest.approx(abs(of_men - of_women))
        assert difference.difference.low <= difference.difference.value
        assert difference.difference.value <= difference.difference.high
    primary = found.differences[GroupMetric.APPROVAL_AMONG_REPAID]
    assert (primary.highest, primary.lowest) == ("men", "women")
    assert found.approval_ratio is not None
    assert found.approval_ratio.value == pytest.approx(200 / 260)


def test_the_result_agrees_with_fairlearn() -> None:
    rng = np.random.default_rng(1)
    table = pd.DataFrame({"SEX": rng.integers(1, 3, 6_000), "AGE": rng.integers(21, 75, 6_000)})
    table["p"] = rng.random(6_000) * np.where(table["SEX"] == 1, 0.5, 0.6)
    table["bad"] = (rng.random(6_000) < table["p"]).astype(int)
    result = measure(table)
    groups = name_groups(table["SEX"], table["AGE"])
    repaid = table["bad"] == 0
    approved = table["p"] < 0.18

    for attribute in Attribute:
        found = result.comparison(attribute)
        for metric, rows in (
            (GroupMetric.APPROVAL_AMONG_REPAID, repaid),
            (GroupMetric.APPROVAL_RATE, repaid | True),
        ):
            theirs = MetricFrame(
                metrics=selection_rate,
                y_true=table["bad"][rows],
                y_pred=approved[rows],
                sensitive_features=groups[attribute.value][rows],
            )
            for name in names_of(attribute):
                assert value(found, name, metric) == pytest.approx(theirs.by_group[name])
            ours = found.differences[metric].difference.value
            assert ours == pytest.approx(theirs.difference())
        assert found.approval_ratio is not None
        assert found.approval_ratio.value == pytest.approx(theirs.ratio())


@pytest.mark.parametrize(
    ("rows", "defaults", "suppressed"),
    [
        (MIN_ROWS, MIN_DEFAULTS, False),
        (MIN_ROWS - 1, MIN_DEFAULTS, True),
        (MIN_ROWS, MIN_DEFAULTS - 1, True),
    ],
)
def test_a_group_below_a_limit_is_named_and_not_measured(
    rows: int, defaults: int, suppressed: bool
) -> None:
    small = people(1, 35, repaid=(rows - defaults, 0), defaulted=(0, defaults))
    large = people(2, 35, repaid=(500, 100), defaulted=(50, 100))

    found = measure(small, large).comparison(Attribute.GENDER)

    men = next(group for group in found.groups if group.name == "men")
    assert (men.rows, men.suppressed) == (rows, suppressed)
    assert (found.differences == {}) == suppressed
    assert (found.approval_ratio is None) == suppressed


def test_a_group_without_anybody_is_listed_as_suppressed() -> None:
    result = measure(people(1, 35, repaid=(300, 100), defaulted=(50, 50)))

    both = result.comparison(Attribute.GENDER_AND_AGE)
    assert len(both.groups) == 6
    assert [group.name for group in both.groups if not group.suppressed] == ["men 30 to 44"]


def test_a_group_in_which_nobody_is_approved_has_no_default_rate() -> None:
    refused = people(1, 35, repaid=(0, 300), defaulted=(0, 100))
    result = measure(refused, people(2, 35, repaid=(300, 0), defaulted=(100, 0)))

    found = result.comparison(Attribute.GENDER)
    assert GroupMetric.DEFAULT_RATE_AMONG_APPROVED not in found.differences
    assert found.differences[GroupMetric.APPROVAL_AMONG_REPAID].difference.value == 1
    assert found.approval_ratio is not None
    assert found.approval_ratio.value == 0


@pytest.mark.parametrize(
    ("age", "band"),
    [(21, "under 30"), (29, "under 30"), (30, "30 to 44"), (44, "30 to 44"), (45, "45 and over")],
)
def test_age_bands_begin_where_their_name_says(age: int, band: str) -> None:
    groups = name_groups(pd.Series([2]), pd.Series([age]))

    assert groups.iloc[0].to_dict() == {
        "gender": "women",
        "age": band,
        "gender_and_age": f"women {band}",
    }


def test_people_of_60_and_over_are_counted_as_too_few_alone() -> None:
    old = people(1, 60, repaid=(3, 0), defaulted=(0, 0))

    result = measure(old, people(1, 59, repaid=(300, 0), defaulted=(0, 60)))

    assert result.too_few == {"60 and over": 3}
    [last] = [g for g in result.comparison(Attribute.AGE).groups if g.name == "45 and over"]
    assert last.rows == 363


def test_unknown_codes_and_lengths_are_refused() -> None:
    with pytest.raises(ValueError, match="belongs to no group"):
        name_groups(pd.Series([3]), pd.Series([30]))
    with pytest.raises(ValueError, match="needs an age"):
        name_groups(pd.Series([1]), pd.Series([float("nan")]))
    with pytest.raises(ValueError, match="an outcome, a probability and a lane"):
        Predictions(np.array([0, 1]), np.array([0.1]), [Lane.BORDERLINE], 0.18)
