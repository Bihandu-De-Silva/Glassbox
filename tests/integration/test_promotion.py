"""Only a candidate that passes every gate, with a written reason, becomes a bundle that runs."""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from training import promote_candidate, small_candidate

from glassbox.api import create_app
from glassbox.modeling.bundle import BundleError, Gate, GateResult, load_bundle
from glassbox.pipeline import Candidate, write_candidate
from glassbox.promotion import REPLAY_FILE, PromotionError, promote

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
    return promote(folder / "run", candidate.data, folder / "out", gates, lambda _: answer)


def written(folder: Path) -> list[Path]:
    return list((folder / "out").iterdir()) if (folder / "out").exists() else []


def test_a_promoted_bundle_carries_the_reason_and_every_gate(tmp_path: Path) -> None:
    bundle = promote_with(tmp_path, answer=" It is good enough ")

    promotion = load_bundle(bundle).manifest.promotion
    assert promotion is not None
    assert promotion.rationale == "It is good enough"
    assert promotion.source == "synthetic"
    assert {gate.name: gate.result for gate in promotion.gates} == {
        "performance": GateResult.PASSED,
        "calibration": GateResult.PASSED,
        "replay": GateResult.PASSED,
        "fairness": GateResult.NOT_EVALUATED,
        "explanations": GateResult.NOT_EVALUATED,
    }
    assert promotion.demo_only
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
        promote(tmp_path / "run", candidate.data, tmp_path / "out", limits, reason)

    assert "99 of 100 equal" in str(error.value)
    assert written(tmp_path) == []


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
        promote(tmp_path / "run", data, tmp_path / "out", limits, reason)


def test_an_interrupted_promotion_leaves_nothing_behind(tmp_path: Path) -> None:
    candidate = small_candidate()
    write_candidate(candidate, tmp_path / "run")

    def interrupt(_: Sequence[Gate]) -> str:
        assert written(tmp_path)  # The copy is being checked at this moment.
        raise KeyboardInterrupt

    limits = candidate.configuration.model.gates
    with pytest.raises(KeyboardInterrupt):
        promote(tmp_path / "run", candidate.data, tmp_path / "out", limits, interrupt)

    assert written(tmp_path) == []


def test_a_promoted_bundle_is_never_replaced(tmp_path: Path) -> None:
    promote_candidate(small_candidate(), tmp_path)
    run = tmp_path / "run"
    limits = small_candidate().configuration.model.gates

    with pytest.raises(BundleError, match="already exists"):
        promote(run, small_candidate().data, tmp_path / "bundles", limits, reason)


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
