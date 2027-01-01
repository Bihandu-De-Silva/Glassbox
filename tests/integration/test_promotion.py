"""Only a candidate that passes every gate, with a written reason, becomes a bundle that runs."""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from training import (
    EXPLAINED,
    REASON_TEXTS,
    example_report,
    promote_candidate,
    small_candidate,
)

from glassbox import promotion
from glassbox.api import create_app
from glassbox.domain import Explanation, FairnessReport, GateResult
from glassbox.explain import checks
from glassbox.modeling.bundle import Bundle, BundleError, Gate, load_bundle
from glassbox.pipeline import Candidate, write_candidate
from glassbox.promotion import (
    REJECTED_FILE,
    REPLAY_FILE,
    PromotionError,
    find_active,
    promote,
)

# Everything as in a real promotion, with fewer explanations to check
quick_promote = partial(
    promote,
    audit=example_report,
    acknowledge=lambda _: "I have seen it",
    texts=REASON_TEXTS,
    cases=EXPLAINED,
)

type Change = Callable[[dict[str, Any]], object]


def reason(_: Sequence[Gate]) -> str:
    return "Better than the logistic regression"


def promote_with(
    folder: Path, metrics: Change = lambda _: None, *, answer: str = "good", **limits: float
) -> Path:
    """Promote the small model after a change of its metrics or of the limits."""
    candidate = small_candidate()
    changed = json.loads(json.dumps(candidate.metrics))
    metrics(changed)

    class Changed(Candidate):
        @property
        def metrics(self) -> dict[str, Any]:
            return changed

    write_candidate(Changed(**vars(candidate)), folder / "run")
    gates = candidate.configuration.model.gates.model_copy(update=limits)
    return quick_promote(folder / "run", candidate.data, folder / "out", gates, lambda _: answer)


def written(folder: Path) -> list[Path]:
    return list((folder / "out").iterdir()) if (folder / "out").exists() else []


def test_a_promoted_bundle_carries_the_reason_and_every_gate(tmp_path: Path) -> None:
    bundle = promote_with(tmp_path, answer=" It is good enough ")

    found = load_bundle(bundle).manifest.promotion
    assert found is not None
    assert found.rationale == "It is good enough"
    assert found.source == "synthetic"
    assert {gate.name: gate.result for gate in found.gates} == {
        "performance": GateResult.PASSED,
        "calibration": GateResult.PASSED,
        "replay": GateResult.PASSED,
        "explanations": GateResult.PASSED,
        "fairness": GateResult.WARNING,
    }
    assert found.warnings
    assert found.acknowledgement == "I have seen it"
    assert load_bundle(bundle).fairness == example_report(load_bundle(bundle))
    assert found.explanation_checks["cases"] == EXPLAINED
    assert found.explanation_checks["failed"] == 0
    assert found.demo_only
    assert written(tmp_path) == [bundle]


def test_a_weak_model_is_not_promoted(tmp_path: Path) -> None:
    with pytest.raises(PromotionError, match="Not promoted, because of: performance") as error:
        promote_with(tmp_path, min_roc_auc=0.99)

    assert "at least 0.99" in str(error.value)
    assert written(tmp_path) == []


def test_the_calibration_gate_allows_for_chance_and_nothing_more(tmp_path: Path) -> None:
    def with_error(value: float, by_chance: float) -> Change:
        def change(metrics: dict[str, Any]) -> None:
            metrics["ladder"]["lightgbm"]["calibration_error"]["value"] = value
            metrics["calibration"]["sigmoid on log-odds"]["error_by_chance"] = by_chance

        return change

    promote_with(tmp_path / "small", with_error(0.009, by_chance=0.001))
    promote_with(tmp_path / "chance", with_error(0.019, by_chance=0.02))
    with pytest.raises(PromotionError, match="because of: calibration"):
        promote_with(tmp_path / "large", with_error(0.021, by_chance=0.02))


@pytest.mark.parametrize("field", ["probability", "lane", "flags"])
def test_a_decision_that_cannot_be_repeated_stops_the_promotion(tmp_path: Path, field: str) -> None:
    candidate = small_candidate()
    write_candidate(candidate, tmp_path / "run")
    file = tmp_path / "run" / REPLAY_FILE
    decisions = json.loads(file.read_bytes())
    other = {"probability": 0.5, "lane": "other", "flags": ["other"]}
    next(iter(decisions.values()))[field] = other[field]
    file.write_text(json.dumps(decisions), encoding="utf-8")
    limits = candidate.configuration.model.gates

    with pytest.raises(PromotionError, match="because of: replay") as error:
        quick_promote(tmp_path / "run", candidate.data, tmp_path / "out", limits, reason)

    assert "99 of 100 equal" in str(error.value)
    assert written(tmp_path) == []


def test_a_model_with_a_broken_explanation_is_not_promoted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    explain = checks.explain_case

    def shifted(*arguments: Any) -> Explanation:
        found = explain(*arguments)
        wrong = found.contributions.model_copy(update={"base": found.contributions.base + 0.01})
        return found.model_copy(update={"contributions": wrong})

    monkeypatch.setattr(checks, "explain_case", shifted)

    with pytest.raises(PromotionError, match="because of: explanations") as error:
        promote_with(tmp_path)

    assert f"{EXPLAINED} of {EXPLAINED} cases wrong (sum)" in str(error.value)
    assert written(tmp_path) == []


def test_a_sample_without_every_lane_is_not_enough(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = checks.check_explanations
    monkeypatch.setattr(
        promotion, "check_explanations", lambda *a: check(*a) | {"decline_proposed": 0}
    )

    with pytest.raises(PromotionError, match="no case from decline_proposed"):
        promote_with(tmp_path)


def with_first_check(result: GateResult) -> Callable[[Bundle], FairnessReport]:
    """The example, with another result for its first check."""

    def audit(bundle: Bundle) -> FairnessReport:
        report = example_report(bundle)
        first = report.checks[0].model_copy(update={"result": result})
        return report.model_copy(update={"checks": (first, *report.checks[1:])})

    return audit


def promote_audited(folder: Path, audit: Callable[[Bundle], FairnessReport], said: str) -> Path:
    candidate = small_candidate()
    write_candidate(candidate, folder / "run")
    limits = candidate.configuration.model.gates
    acknowledge: Callable[[Sequence[str]], str] = lambda _: said  # noqa: E731
    return quick_promote(
        folder / "run",
        candidate.data,
        folder / "out",
        limits,
        reason,
        audit=audit,
        acknowledge=acknowledge,
    )


def test_an_unfair_model_is_refused_and_the_reason_is_kept(tmp_path: Path) -> None:
    with pytest.raises(PromotionError, match="because of: fairness") as error:
        promote_audited(tmp_path, with_first_check(GateResult.FAILED), "it is fine")

    assert "equal_opportunity, " in str(error.value)  # The metric and its groups
    assert " against " in str(error.value)
    assert written(tmp_path) == []
    kept = json.loads((tmp_path / "run" / REJECTED_FILE).read_bytes())
    assert FairnessReport.model_validate(kept["fairness"]).result is GateResult.FAILED
    assert {gate["name"]: gate["result"] for gate in kept["gates"]}["fairness"] == "failed"


def test_a_warning_needs_a_written_answer(tmp_path: Path) -> None:
    with pytest.raises(PromotionError, match="every warning needs an answer"):
        promote_audited(tmp_path, example_report, "  ")

    assert written(tmp_path) == []


def test_groups_that_cannot_be_compared_leave_a_bundle_for_the_demo_only(tmp_path: Path) -> None:
    bundle = promote_audited(tmp_path, with_first_check(GateResult.NOT_EVALUATED), "seen")

    promotion = load_bundle(bundle).manifest.promotion
    assert promotion is not None
    assert promotion.gates[-1].result is GateResult.NOT_EVALUATED
    assert promotion.demo_only


def test_the_active_model_is_found_or_has_to_be_named(tmp_path: Path) -> None:
    out = tmp_path / "bundles"
    assert find_active(out, None, "synthetic") is None
    first = promote_candidate(small_candidate(), tmp_path)

    found = find_active(out, None, "synthetic")
    assert found is not None
    assert found.manifest.bundle_id == first.name
    with pytest.raises(PromotionError, match="no promoted model for real customers"):
        find_active(out, None, "real")
    with pytest.raises(PromotionError, match="no bundle with the name other"):
        find_active(out, "other", "synthetic")
    (out / "another").mkdir()
    with pytest.raises(PromotionError, match="Name the active one"):
        find_active(out, None, "synthetic")
    assert find_active(out, first.name, "synthetic") is not None


def test_an_empty_reason_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PromotionError, match="needs a reason"):
        promote_with(tmp_path, answer="  ")

    assert written(tmp_path) == []


def test_other_data_is_refused(tmp_path: Path) -> None:
    candidate = small_candidate()
    write_candidate(candidate, tmp_path / "run")
    data = replace(candidate.data, data_sha256="0" * 64)
    limits = candidate.configuration.model.gates

    with pytest.raises(PromotionError, match="other data"):
        quick_promote(tmp_path / "run", data, tmp_path / "out", limits, reason)


def test_an_interrupted_promotion_leaves_nothing_behind(tmp_path: Path) -> None:
    candidate = small_candidate()
    write_candidate(candidate, tmp_path / "run")

    def interrupt(_: Sequence[Gate]) -> str:
        assert written(tmp_path)  # The copy is being checked at this moment.
        raise KeyboardInterrupt

    limits = candidate.configuration.model.gates
    with pytest.raises(KeyboardInterrupt):
        quick_promote(tmp_path / "run", candidate.data, tmp_path / "out", limits, interrupt)

    assert written(tmp_path) == []


def test_a_promoted_bundle_is_never_replaced(tmp_path: Path) -> None:
    promote_candidate(small_candidate(), tmp_path)
    run = tmp_path / "run"
    limits = small_candidate().configuration.model.gates

    with pytest.raises(BundleError, match="already exists"):
        quick_promote(run, small_candidate().data, tmp_path / "bundles", limits, reason)


# The service


def start(monkeypatch: pytest.MonkeyPatch, folder: Path, environment: str) -> None:
    monkeypatch.setenv("GLASSBOX_BUNDLE_DIR", str(folder))
    monkeypatch.setenv("GLASSBOX_ENV", environment)
    with TestClient(create_app()):
        pass


@pytest.mark.usefixtures("engine", "settings")
def test_a_demo_only_bundle_runs_in_demo_mode_only(
    bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start(monkeypatch, bundle.parent, "demo")
    with pytest.raises(BundleError, match="for demo use only"):
        start(monkeypatch, bundle.parent, "production")


@pytest.mark.usefixtures("engine", "settings")
def test_a_candidate_does_not_run_at_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = write_candidate(small_candidate(), tmp_path / "run")
    (tmp_path / "run" / REPLAY_FILE).unlink()

    with pytest.raises(BundleError, match="only a candidate"):
        start(monkeypatch, folder.parent, "demo")


@pytest.mark.usefixtures("engine", "settings")
def test_what_an_interruption_left_behind_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = promote_candidate(small_candidate(), tmp_path)
    (bundle.parent / ".unfinished-x").mkdir()

    start(monkeypatch, bundle.parent, "demo")
