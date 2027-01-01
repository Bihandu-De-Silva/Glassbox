"""Decide whether a trained candidate may run: spec section 6.5.

Lies beside the packages, like `pipeline.py`, because the gates need several of them.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from glassbox.config import GateLimits, ReasonTexts
from glassbox.domain import FairnessReport, GateResult, Lane, ScoreFlag
from glassbox.explain.checks import CASES, CHECKS, check_explanations
from glassbox.modeling.bundle import (
    Bundle,
    Gate,
    Promotion,
    finish_bundle,
    load_bundle,
)
from glassbox.modeling.dataset import Dataset
from glassbox.policy import decide

REPLAY_FILE = "replay.json"
REPLAYED = 100
_TOLERANCE = 1e-9
REJECTED_FILE = "rejected.json"


class PromotionError(ValueError):
    """The candidate stays a candidate. Nothing was written."""


def describe_gates(gates: Sequence[Gate]) -> str:
    """Return one line per gate with its value, limit and result."""
    width = max(len(gate.name) for gate in gates)
    return "\n".join(
        f"  {gate.name:<{width}}  {gate.result.value:<13}  {gate.value}  (limit: {gate.limit})"
        for gate in gates
    )


def score_like_the_service(bundle: Bundle, raw: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """Score one customer at a time, from raw columns to the lane."""
    results = {}
    for customer in raw.index:
        [probability], [flags] = bundle.score(raw.loc[[customer]])
        lane = decide(float(probability), flags, bundle.policy)
        results[str(customer)] = expected_result(float(probability), flags, lane)
    return results


def expected_result(
    probability: float, flags: frozenset[ScoreFlag], lane: Lane
) -> dict[str, float | str | list[str]]:
    """Return a result in the form of `replay.json`."""
    return {"probability": probability, "flags": sorted(flags), "lane": lane.value}


def promote(
    run: Path,
    data: Dataset,
    out: Path,
    limits: GateLimits,
    ask_rationale: Callable[[Sequence[Gate]], str],
    *,
    audit: Callable[[Bundle], FairnessReport],
    acknowledge: Callable[[Sequence[str]], str],
    texts: ReasonTexts,
    cases: int = CASES,
) -> Path:
    """Check every gate, ask for the reason, and write the finished bundle into `out`.

    `audit` measures how the model treats groups, and `acknowledge` asks what to say about each
    warning. `cases` says how many explanations are checked. Only tests and the demo take fewer
    than 500. A model that fails leaves its results in `rejected.json` in the folder of the run.
    """
    folders = [path for path in run.iterdir() if path.is_dir()]
    if len(folders) != 1:
        raise PromotionError(f"{run}: holds no complete candidate")
    candidate = load_bundle(folders[0])
    if candidate.manifest.data_sha256 != data.data_sha256:
        raise PromotionError("the candidate was trained on other data than the prepared one")
    metrics = json.loads((folders[0] / "metrics.json").read_bytes())
    expected = json.loads((run / REPLAY_FILE).read_bytes())

    (run / REJECTED_FILE).unlink(missing_ok=True)

    def judge(finished: Bundle) -> tuple[Promotion, FairnessReport]:
        # The customers whose results are published, and none that the model was fitted on
        measured = data.raw.loc[data.parts[metrics["measured_on"]]]
        checked = check_explanations(measured, finished, texts, cases)
        fairness = audit(finished)
        gates = [
            _performance(metrics, limits),
            _calibration(metrics, limits),
            _replay(finished, data, expected),
            _explanations(checked, cases),
            _fairness(fairness),
        ]
        if failed := [gate.name for gate in gates if gate.result is GateResult.FAILED]:
            _keep_rejection(run, gates, checked, fairness)
            raise PromotionError(
                f"{describe_gates(gates)}\nNot promoted, because of: {', '.join(failed)}\n"
                f"The results are in {run / REJECTED_FILE}"
            )
        rationale = ask_rationale(gates).strip()
        if not rationale:
            raise PromotionError("a promotion needs a reason, in your own words")
        warnings = [str(check) for check in fairness.having(GateResult.WARNING)]
        acknowledgement = acknowledge(warnings).strip() if warnings else None
        if warnings and not acknowledgement:
            raise PromotionError("every warning needs an answer, in your own words")
        incomplete = any(gate.result is GateResult.NOT_EVALUATED for gate in gates)
        promotion = Promotion(
            promoted_at=datetime.now(UTC),
            rationale=rationale,
            gates=tuple(gates),
            source=metrics["source"],
            explanation_checks=checked,
            warnings=tuple(warnings),
            acknowledgement=acknowledgement,
            # Invented customers say nothing about real ones, whatever the gates say.
            demo_only=incomplete or metrics["source"] != "real",
        )
        return promotion, fairness

    return finish_bundle(folders[0], out, judge)


def find_active(out: Path, name: str | None, source: str) -> Bundle | None:
    """Return the bundle in use, which the next one may not fall far behind.

    Without any there is nothing to compare with. With several, somebody has to say which it is.
    """
    # A dot marks a promotion that was interrupted.
    found = out.iterdir() if out.is_dir() else ()
    names = sorted(path.name for path in found if not path.name.startswith("."))
    if name is None and len(names) > 1:
        raise PromotionError(f"{out}: several bundles. Name the active one of {', '.join(names)}")
    if name is not None and name not in names:
        raise PromotionError(f"{out}: no bundle with the name {name}")
    if not names:
        return None
    active = load_bundle(out / (name or names[0]))
    promotion = active.manifest.promotion
    if promotion is None or promotion.source != source:
        raise PromotionError(
            f"{out / active.manifest.bundle_id}: is no promoted model for {source} customers, so "
            "the two cannot be compared. Use another folder with --out"
        )
    return active


def _keep_rejection(
    run: Path, gates: Sequence[Gate], checked: Mapping[str, int], fairness: FairnessReport
) -> None:
    """Keep why a model was refused. An unfavourable result is a result too."""
    content = {
        "rejected_at": datetime.now(UTC).isoformat(),
        "gates": [gate.model_dump(mode="json") for gate in gates],
        "explanation_checks": dict(checked),
        "fairness": fairness.model_dump(mode="json"),
    }
    (run / REJECTED_FILE).write_text(
        json.dumps(content, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def _fairness(report: FairnessReport) -> Gate:
    """Name the checks that decided, with their groups."""
    decisive = report.having(report.result)
    if report.result is GateResult.PASSED:
        value = f"{len(decisive)} of {len(decisive)} checks passed"
    else:
        value = "; ".join(str(check) for check in decisive)
    if report.active_model is None:
        value += "; no active model to compare with"
    limits = report.limits
    limit = (
        f"{limits['equal_opportunity_difference_max']:.2f} between groups, "
        f"{limits['calibration_gap_max']:.2f} in calibration, "
        f"{limits['max_regression_vs_active']:.2f} worse than the active model"
    )
    return Gate(name="fairness", value=value, limit=limit, result=report.result)


def _performance(metrics: dict[str, Any], limits: GateLimits) -> Gate:
    value = metrics["ladder"]["lightgbm"]["roc_auc"]["value"]
    return _gate(
        "performance",
        f"ROC-AUC {value:.4f}",
        f"at least {limits.min_roc_auc:.2f}",
        value >= limits.min_roc_auc,
    )


def _calibration(metrics: dict[str, Any], limits: GateLimits) -> Gate:
    """Allow for chance: a perfectly calibrated model also shows an error in a small sample."""
    value = metrics["ladder"]["lightgbm"]["calibration_error"]["value"]
    chance = metrics["calibration"]["sigmoid on log-odds"]["error_by_chance"]
    limit = f"at most {limits.max_calibration_error:.4f}, or {chance:.4f} by chance"
    highest = max(limits.max_calibration_error, chance)
    return _gate("calibration", f"error {value:.4f}", limit, value <= highest)


def _replay(finished: Bundle, data: Dataset, expected: dict[str, dict[str, Any]]) -> Gate:
    raw = data.raw.loc[[int(customer) for customer in expected]]
    results = score_like_the_service(finished, raw)
    equal = sum(
        abs(result["probability"] - expected[customer]["probability"]) <= _TOLERANCE
        and result["lane"] == expected[customer]["lane"]
        and result["flags"] == expected[customer]["flags"]
        for customer, result in results.items()
    )
    passed = equal == len(expected) == REPLAYED
    return _gate(
        "replay", f"{equal} of {len(expected)} equal", f"{REPLAYED} equal decisions", passed
    )


def _explanations(checked: Mapping[str, int], cases: int) -> Gate:
    """Every case must pass every check, and every lane must be in the sample."""
    missing = [lane.value for lane in Lane if not checked[lane]]
    broken = [name for name in CHECKS if checked[f"wrong_{name}"]]
    value = f"{checked['failed']} of {checked['cases']} cases wrong"
    if broken:
        value += f" ({', '.join(broken)})"
    if missing:
        value += f", no case from {', '.join(missing)}"
    passed = not checked["failed"] and not missing and checked["cases"] == cases
    return _gate("explanations", value, f"0 of {cases} from all lanes", passed)


def _gate(name: str, value: str, limit: str, passed: bool) -> Gate:
    result = GateResult.PASSED if passed else GateResult.FAILED
    return Gate(name=name, value=value, limit=limit, result=result)
