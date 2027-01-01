"""The study of ways to reduce unfairness, on a small number of invented customers."""

import json

import numpy as np
import pandas as pd
import pytest
from training import ROOT

from glassbox.config import ModelSettings
from glassbox.fairness.mitigation import BASELINE, OPTIONS, rank_proxies, weigh
from glassbox.report import (
    MITIGATION_CHART,
    MITIGATION_FILE,
    MITIGATION_RECORD,
    draw_mitigations,
    fill_tables,
    mitigation_tables,
)

DOCS = ROOT / "docs"
STUDY = json.loads((DOCS / MITIGATION_FILE).read_bytes())
RECORD = (DOCS / MITIGATION_RECORD).read_text(encoding="utf-8")


def test_the_weights_give_every_group_the_same_default_rate() -> None:
    group = pd.Series(["a"] * 6 + ["b"] * 4)
    target = pd.Series([1, 1, 1, 0, 0, 0, 1, 0, 0, 0])

    weights = weigh(target, group)

    assert weights.sum() == pytest.approx(10)
    for name in ("a", "b"):
        inside = group == name
        rate = weights[inside & (target == 1)].sum() / weights[inside].sum()
        assert rate == pytest.approx(target.mean())


def test_the_feature_that_gives_a_group_away_is_the_strongest_proxy() -> None:
    rng = np.random.default_rng(0)
    gender = pd.Series(["men", "women"] * 100)
    groups = pd.DataFrame({"gender": gender, "age": ["under 30"] * 100 + ["30 to 44"] * 100})
    features = pd.DataFrame(
        {
            "noise": rng.random(200),
            "tells_all": np.where(gender == "men", np.nan, 1.0),
        }
    )

    strength = rank_proxies(features, groups)

    assert list(strength) == ["tells_all", "noise"]
    assert strength["tells_all"] == 1
    assert 0.5 <= strength["noise"] < 0.65


def test_only_thresholds_per_group_need_the_group_at_a_decision() -> None:
    assert [name for name, option in OPTIONS.items() if option.obstacle] == ["threshold_optimizer"]
    assert OPTIONS["threshold_optimizer"].needs_groups == "at every decision"


def test_the_record_and_the_chart_repeat_the_published_study() -> None:
    assert fill_tables(RECORD, mitigation_tables(STUDY), MITIGATION_RECORD) == RECORD
    assert (DOCS / MITIGATION_CHART).read_text(encoding="utf-8") == draw_mitigations(STUDY)
    metrics = json.loads((DOCS / "model_metrics.json").read_bytes())
    assert STUDY["candidate_model_sha256"] == metrics["model_sha256"]


def test_the_record_draws_the_conclusions_of_the_study() -> None:
    options, limit = STUDY["options"], STUDY["limit"]
    gap = {
        name: found["gaps"]["gender_and_age"]["difference"]["value"]
        for name, found in options.items()
    }

    assert limit == 0.05
    assert all(gap[name] > limit for name, option in OPTIONS.items() if not option.obstacle)
    assert gap["threshold_optimizer"] < limit
    assert min(gap, key=lambda name: gap[name] + bool(OPTIONS[name].obstacle)) == (
        "exponentiated_gradient"
    )
    change = options["exponentiated_gradient"]["gap_minus_baseline"]
    assert change["low"] < 0 < change["high"]
    assert options["without_proxies"]["gap_minus_baseline"]["low"] > 0
    assert options["exponentiated_gradient"]["profit_minus_baseline"]["value"] > 0
    assert all(
        options[BASELINE]["gaps"][one]["difference"]["value"] < limit for one in ("gender", "age")
    )


def test_the_settings_of_the_training_have_no_place_for_weights() -> None:
    assert not {name for name in ModelSettings.model_fields if "weight" in name}
