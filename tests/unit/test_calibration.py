"""Calibrated probabilities mean what they say, and keep everybody in the same order."""

import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression
from training import EXPLAINED, promote_candidate, small_candidate

from glassbox.fairness.published import FAIRNESS_FILE, PublishedFairness
from glassbox.fairness_report import GROUPS_CHART, REPORT_FILE, main_finding
from glassbox.modeling.bundle import load_bundle
from glassbox.modeling.metrics import reliability
from glassbox.pipeline import Candidate, write_candidate
from glassbox.report import CHART_FILE, METRICS_FILE, draw_reliability, write_report


@pytest.fixture
def candidate() -> Candidate:
    return small_candidate()


def test_the_bundle_computes_the_same_probability_as_scikit_learn(
    candidate: Candidate, tmp_path: Path
) -> None:
    booster = candidate.result.model.booster
    features, target = candidate.data.rows("calib")
    unseen, _ = candidate.data.rows("policy")
    sigmoid = LogisticRegression(alpha=0).fit(
        np.asarray(booster.predict(features, raw_score=True)).reshape(-1, 1), target
    )
    log_odds = np.asarray(booster.predict(unseen, raw_score=True)).reshape(-1, 1)

    from_json = load_bundle(write_candidate(candidate, tmp_path)).model.predict(unseen)

    np.testing.assert_allclose(from_json, sigmoid.predict_proba(log_odds)[:, 1], atol=1e-12)


def test_calibration_keeps_the_order_and_isotonic_loses_distinct_scores(
    candidate: Candidate,
) -> None:
    methods = candidate.calibration

    chosen, none = methods["sigmoid on log-odds"], methods["none"]
    assert chosen.metrics["roc_auc"] == none.metrics["roc_auc"]
    assert chosen.distinct_scores == none.distinct_scores
    assert methods["isotonic"].distinct_scores < 0.2 * chosen.distinct_scores
    # scikit-learn fits the sigmoid on other numbers, but both must tell the same story.
    other = methods["sigmoid on probabilities"].metrics["log_loss"].value
    assert chosen.metrics["log_loss"].value == pytest.approx(other, abs=0.01)


def test_the_chart_has_the_same_groups_as_the_calibration_error(candidate: Candidate) -> None:
    features, _ = candidate.data.rows("policy")
    error = candidate.ladder["lightgbm"]["calibration_error"].value

    bins = candidate.reliability

    assert sum(one.rows for one in bins) == len(features)
    gaps = [one.rows * abs(one.predicted - one.observed.value) for one in bins]
    assert sum(gaps) / len(features) == pytest.approx(error)
    assert all(one.observed.low <= one.observed.value <= one.observed.high for one in bins)
    assert draw_reliability([asdict(one) for one in bins]).count("<circle") == len(bins)


def test_a_group_without_a_default_still_has_an_interval() -> None:
    [low, high] = reliability([0] * 50 + [1] * 50, [0.1] * 50 + [0.9] * 50)

    assert (low.observed.value, low.observed.low) == (0, 0)
    assert 0.05 < low.observed.high < 0.1
    assert high.observed.high == 1


def test_the_report_copies_the_metrics_and_draws_the_chart(
    candidate: Candidate, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="has judged is published"):
        write_report(write_candidate(candidate, tmp_path / "candidate"), tmp_path)
    bundle = promote_candidate(candidate, tmp_path)

    write_report(bundle, tmp_path)

    published = json.loads((tmp_path / METRICS_FILE).read_text(encoding="utf-8"))
    fairness = PublishedFairness.model_validate_json((tmp_path / FAIRNESS_FILE).read_bytes())
    assert fairness.promoted
    assert fairness.report == load_bundle(bundle).fairness
    assert published.pop("fairness_sha256") == fairness.sha256
    report = (tmp_path / REPORT_FILE).read_text(encoding="utf-8")
    assert report.startswith(f"# Fairness report\n\n**{main_finding(fairness.report)}**")
    assert "**invented** customers" in report
    assert "| too few people |" in report  # The group that is too small is named.
    assert "too few people" in (tmp_path / GROUPS_CHART).read_text(encoding="utf-8")
    assert published.pop("model_sha256") == load_bundle(bundle).manifest.files["model.txt"]
    assert published.pop("explanations")["cases"] == EXPLAINED
    assert published == json.loads((bundle / "metrics.json").read_bytes())
    assert (tmp_path / CHART_FILE).read_text(encoding="utf-8").startswith("<svg")
