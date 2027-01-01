"""The published numbers come from one model, and the model card repeats them exactly."""

import json

import pytest
from training import ROOT

from glassbox.config import load_feature_registry, load_policy_assumptions
from glassbox.report import CARD_FILE, CHART_FILE, METRICS_FILE, draw_reliability, fill_card

DOCS = ROOT / "docs"
CARD = (DOCS / CARD_FILE).read_text(encoding="utf-8")
METRICS = json.loads((DOCS / METRICS_FILE).read_bytes())
PRICES = json.loads((DOCS / "price_of_restraint.json").read_bytes())


def test_every_table_matches_the_published_metrics() -> None:
    assert fill_card(CARD, METRICS, PRICES) == CARD
    assert (DOCS / CHART_FILE).read_text(encoding="utf-8") == draw_reliability(
        METRICS["reliability"]
    )


def test_a_changed_number_is_noticed() -> None:
    changed = json.loads(json.dumps(METRICS))
    changed["ladder"]["lightgbm"]["roc_auc"]["value"] = 0.9

    assert fill_card(CARD, changed, PRICES) != CARD


def test_prices_of_another_model_are_refused() -> None:
    with pytest.raises(ValueError, match="belongs to another model"):
        fill_card(CARD, METRICS | {"model_sha256": "0" * 64}, PRICES)


def test_the_text_repeats_the_numbers_of_the_tables() -> None:
    ladder, gain = METRICS["ladder"]["lightgbm"], METRICS["gain_over_logistic_regression"]
    profit = {name: abs(value) for name, value in gain["expected_profit"].items()}

    for sentence in (
        f"Met: {ladder['roc_auc']['value']:.3f}",
        f"Above 0.01 at {ladder['calibration_error']['value']:.3f}",
        f"by {gain['roc_auc']['value']:.3f} ROC-AUC "
        f"({gain['roc_auc']['low']:.3f} to {gain['roc_auc']['high']:.3f})",
        f"It is {profit['value']:.4f} lower, with an interval from {profit['low']:.4f} lower "
        f"to {profit['high']:.4f} higher",
    ):
        assert sentence in CARD
    assert gain["expected_profit"]["low"] < gain["expected_profit"]["value"] < 0
    assert gain["expected_profit"]["high"] > 0


def test_the_text_about_the_latest_status_repeats_the_metrics() -> None:
    status = METRICS["latest_status"]
    benchmarks = PRICES["benchmarks"]

    assert f"In {status['proposed_declines_flagged']:.0%} of the proposed declines" in CARD
    assert f"in the median case, it is {status['median_share']:.0%}" in CARD
    lost = -benchmarks["without_latest_status"]["minus_candidate"]["roc_auc"]["value"]
    assert lost > benchmarks["unrestricted"]["minus_candidate"]["roc_auc"]["value"]


def test_the_card_describes_the_committed_configuration() -> None:
    features = load_feature_registry(ROOT / "configs/features.yaml").features
    policy = load_policy_assumptions(ROOT / "configs/policy.yaml")

    assert METRICS["source"] == PRICES["source"] == "real"
    assert len(features) == 15
    assert sum(feature.monotone != 0 for feature in features) == 13
    assert METRICS["policy"] | policy.model_dump() == METRICS["policy"]
    assert f"break-even of {policy.break_even:.3f}" in CARD


def test_the_card_promises_no_more_than_it_may() -> None:
    assert "compliant" not in CARD.lower()
    assert "The `test` split has not been opened" in CARD
