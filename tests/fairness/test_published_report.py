"""The published fairness report is complete, unchanged and judged by the committed limits.

CI cannot audit the real model, because it does not have the data. The report comes from the
machine that has it, and this file trusts that it was measured honestly there.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from training import CONFIGS, ROOT

from glassbox.config import load_fairness_limits
from glassbox.domain import FairnessReport, GateResult
from glassbox.fairness.published import FAIRNESS_FILE, PublishedFairness, find_problems

DOCS = ROOT / "docs"
LIMITS = load_fairness_limits(CONFIGS / "fairness.yaml")
METRICS = json.loads((DOCS / "model_metrics.json").read_bytes())


def write(folder: Path, content: dict[str, Any], signed: bool = False) -> dict[str, Any]:
    """Write a changed report, and return the metrics with its new hash if it is `signed`."""
    (folder / FAIRNESS_FILE).write_text(json.dumps(content), encoding="utf-8")
    if not signed:
        return dict(METRICS)
    return METRICS | {"fairness_sha256": PublishedFairness.model_validate(content).sha256}


@pytest.fixture
def report() -> dict[str, Any]:
    found: dict[str, Any] = json.loads((DOCS / FAIRNESS_FILE).read_bytes())
    return found


def test_the_published_report_is_in_order() -> None:
    assert find_problems(DOCS, METRICS, LIMITS) == []


def test_it_is_about_the_real_customers_and_leaves_test_closed(report: dict[str, Any]) -> None:
    measurement = FairnessReport.model_validate(report["report"]).measurement

    assert (measurement.source, measurement.measured_on) == ("real", "policy")
    assert measurement.rows == 3_000


def test_an_edited_number_is_noticed(tmp_path: Path, report: dict[str, Any]) -> None:
    report["report"]["measurement"]["rows"] += 1

    problems = find_problems(tmp_path, write(tmp_path, report), LIMITS)

    assert problems == ["the report was changed after it was written"]


def test_an_edited_verdict_is_noticed_even_with_a_new_hash(
    tmp_path: Path, report: dict[str, Any]
) -> None:
    for check in report["report"]["checks"]:
        check["result"] = "passed"

    problems = find_problems(tmp_path, write(tmp_path, report, signed=True), LIMITS)

    assert problems == ["the verdicts do not follow from the numbers and the limits"]


def test_looser_limits_are_noticed(tmp_path: Path, report: dict[str, Any]) -> None:
    looser = LIMITS.model_copy(update={"equal_opportunity_difference_max": 0.5})

    assert find_problems(tmp_path, write(tmp_path, report), looser) == [
        "the report was judged by other limits than the committed ones",
        "the verdicts do not follow from the numbers and the limits",
    ]


def test_a_model_beyond_a_limit_cannot_be_published_as_promoted(
    tmp_path: Path, report: dict[str, Any]
) -> None:
    # The first group of the first comparison is far too optimistic
    group = report["report"]["measurement"]["comparisons"][0]["groups"][0]
    group["metrics"]["calibration_gap"] = {"value": -0.09, "low": -0.1, "high": -0.08}
    [check] = [
        one
        for one in report["report"]["checks"]
        if one["check"] == "calibration" and one["groups"] == [group["name"]]
    ]
    check.update(value=group["metrics"]["calibration_gap"], result=GateResult.FAILED.value)
    report["promoted"] = True

    [problem] = find_problems(tmp_path, write(tmp_path, report, signed=True), LIMITS)

    assert "called promoted, but the gate did not pass" in problem
    assert f"calibration, {group['name']}: -0.090" in problem


def test_a_report_of_another_model_or_none_at_all_is_noticed(
    tmp_path: Path, report: dict[str, Any]
) -> None:
    other = write(tmp_path, report) | {"model_sha256": "0" * 64}

    assert find_problems(tmp_path, other, LIMITS) == ["the report belongs to another model"]
    (tmp_path / FAIRNESS_FILE).unlink()
    [problem] = find_problems(tmp_path, other, LIMITS)
    assert "missing" in problem
