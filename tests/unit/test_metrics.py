"""Every metric agrees with a calculation by hand and with scikit-learn."""

import math

import numpy as np
import pytest
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score

from glassbox.modeling.metrics import (
    METRICS,
    Economics,
    calibration_error_by_chance,
    compare,
    measure,
)

ECONOMICS = Economics(threshold=0.5, margin=0.1, loss_given_default=0.45)
RNG = np.random.default_rng(3)
PROBABILITY = RNG.beta(1, 3, 2_000).round(2)  # Rounded, so that many scores are equal
TARGET = (RNG.random(2_000) < PROBABILITY).astype(int)


def test_four_customers_by_hand() -> None:
    found = measure([0, 0, 1, 1], [0.1, 0.4, 0.4, 0.9], ECONOMICS, seed=0)
    value = {name: estimate.value for name, estimate in found.items()}

    assert value["roc_auc"] == pytest.approx(3.5 / 4)  # One pair is a tie.
    assert value["pr_auc"] == pytest.approx((1 + 2 / 3) / 2)
    assert value["brier_score"] == pytest.approx((0.01 + 0.16 + 0.36 + 0.01) / 4)
    assert value["log_loss"] == pytest.approx(
        -(math.log(0.9) + math.log(0.6) + math.log(0.4) + math.log(0.9)) / 4
    )
    # Three bins: 0.1 off by 0.1, the two at 0.4 off by 0.2 together, and 0.9 off by 0.1
    assert value["calibration_error"] == pytest.approx((0.1 + 0.2 + 0.1) / 4)
    assert value["approval_rate"] == 0.75
    assert value["default_rate_among_approved"] == pytest.approx(1 / 3)
    assert value["expected_profit"] == pytest.approx((2 * 0.1 - 0.45) / 4)


def test_ranking_and_probability_metrics_agree_with_scikit_learn() -> None:
    found = measure(TARGET, PROBABILITY, ECONOMICS, seed=0)
    inside = np.clip(PROBABILITY, 1e-15, 1 - 1e-15)

    assert found["roc_auc"].value == pytest.approx(roc_auc_score(TARGET, PROBABILITY))
    assert found["pr_auc"].value == pytest.approx(average_precision_score(TARGET, PROBABILITY))
    assert found["brier_score"].value == pytest.approx(brier_score_loss(TARGET, PROBABILITY))
    assert found["log_loss"].value == pytest.approx(log_loss(TARGET, inside))


def test_calibration_error_uses_ten_bins_of_equal_count() -> None:
    probability = np.sort(RNG.random(1_000))
    target = (RNG.random(1_000) < 0.5).astype(int)
    bins = zip(np.split(probability, 10), np.split(target, 10), strict=True)
    by_hand = np.mean([abs(p.mean() - y.mean()) for p, y in bins])

    found = measure(target, probability, ECONOMICS, seed=0)

    assert found["calibration_error"].value == pytest.approx(by_hand)


def test_every_number_has_an_interval_around_it() -> None:
    found = measure(TARGET, PROBABILITY, ECONOMICS, seed=0)

    assert tuple(found) == METRICS
    assert "accuracy" not in found
    for name, estimate in found.items():
        assert estimate.low < estimate.high, name
        if name != "calibration_error":  # Resampling adds noise to it, so it only grows.
            assert estimate.low <= estimate.value <= estimate.high, name


def test_intervals_are_reproducible_and_follow_the_seed() -> None:
    first, again, other = (measure(TARGET, PROBABILITY, ECONOMICS, seed=seed) for seed in (0, 0, 1))

    assert first == again
    assert first["roc_auc"].low != other["roc_auc"].low
    assert first["roc_auc"].low == pytest.approx(other["roc_auc"].low, abs=0.005)


def test_the_interval_has_the_width_that_theory_expects() -> None:
    found = measure(TARGET, PROBABILITY, ECONOMICS, seed=0)["approval_rate"]
    rate = found.value
    half = 1.96 * math.sqrt(rate * (1 - rate) / len(TARGET))

    assert found.high - found.low == pytest.approx(2 * half, rel=0.15)


def test_a_model_compared_with_itself_shows_no_difference() -> None:
    for name, estimate in compare(TARGET, PROBABILITY, PROBABILITY, ECONOMICS, seed=0).items():
        assert (estimate.value, estimate.low, estimate.high) == (0, 0, 0), name


def test_a_comparison_is_paired_and_therefore_narrower() -> None:
    slightly_worse = np.clip(PROBABILITY + RNG.normal(0, 0.05, len(TARGET)), 0, 1)

    difference = compare(TARGET, PROBABILITY, slightly_worse, ECONOMICS, seed=0)["roc_auc"]
    alone = measure(TARGET, PROBABILITY, ECONOMICS, seed=0)["roc_auc"]

    assert difference.value > 0
    assert difference.high - difference.low < (alone.high - alone.low) / 2


def test_a_rate_among_nobody_is_left_out() -> None:
    nobody = Economics(threshold=0, margin=0.1, loss_given_default=0.45)

    found = measure(TARGET, PROBABILITY, nobody, seed=0)

    assert found["approval_rate"].value == 0
    assert "default_rate_among_approved" not in found


def test_the_error_by_chance_shrinks_with_more_rows() -> None:
    few, many = (calibration_error_by_chance(RNG.beta(1, 3, n), seed=0) for n in (3_000, 30_000))

    assert 0.015 < few < 0.03
    assert many < few / 2


@pytest.mark.parametrize(
    ("target", "probability", "message"),
    [
        ([0, 1], [0.5], "one label and one probability"),
        ([0, 0], [0.5, 0.5], "both must occur"),
        ([0, 2], [0.5, 0.5], "must be 0 and 1"),
        ([0, 1], [0.5, 1.5], "from 0 to 1"),
        ([0, 1], [0.5, math.nan], "from 0 to 1"),
    ],
)
def test_unusable_input_is_refused(
    target: list[int], probability: list[float], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        measure(target, probability, ECONOMICS, seed=0)
