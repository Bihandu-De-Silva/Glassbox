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
from glassbox.domain import Lane, ScoreFlag
from glassbox.explain.checks import CASES, CHECKS, check_explanations
from glassbox.modeling.bundle import (
    Bundle,
    Gate,
    GateResult,
    Promotion,
    finish_bundle,
    load_bundle,
)
from glassbox.modeling.dataset import Dataset
from glassbox.policy import decide

REPLAY_FILE = "replay.json"
REPLAYED = 100
_TOLERANCE = 1e-9
NOT_EVALUATED = {"fairness": "arrives with milestone M5"}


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
    texts: ReasonTexts,
    cases: int = CASES,
) -> Path:
    """Check every gate, ask for the reason, and write the finished bundle into `out`.

    `cases` says how many explanations are checked. Only tests and the demo take fewer than 500.
    """
    folders = [path for path in run.iterdir() if path.is_dir()]
    if len(folders) != 1:
        raise PromotionError(f"{run}: holds no complete candidate")
    candidate = load_bundle(folders[0])
    if candidate.manifest.data_sha256 != data.data_sha256:
        raise PromotionError("the candidate was trained on other data than the prepared one")
    metrics = json.loads((folders[0] / "metrics.json").read_bytes())
    expected = json.loads((run / REPLAY_FILE).read_bytes())

    def judge(finished: Bundle) -> Promotion:
        # The customers whose results are published, and none that the model was fitted on
        measured = data.raw.loc[data.parts[metrics["measured_on"]]]
        checked = check_explanations(measured, finished, texts, cases)
        gates = [
            _performance(metrics, limits),
            _calibration(metrics, limits),
            _replay(finished, data, expected),
            _explanations(checked, cases),
            *(
                Gate(name=name, value="none", limit=why, result=GateResult.NOT_EVALUATED)
                for name, why in NOT_EVALUATED.items()
            ),
        ]
        if failed := [gate.name for gate in gates if gate.result is GateResult.FAILED]:
            raise PromotionError(
                f"{describe_gates(gates)}\nNot promoted, because of: {', '.join(failed)}"
            )
        rationale = ask_rationale(gates).strip()
        if not rationale:
            raise PromotionError("a promotion needs a reason, in your own words")
        incomplete = any(gate.result is GateResult.NOT_EVALUATED for gate in gates)
        return Promotion(
            promoted_at=datetime.now(UTC),
            rationale=rationale,
            gates=tuple(gates),
            source=metrics["source"],
            explanation_checks=checked,
            # Invented customers say nothing about real ones, whatever the gates say.
            demo_only=incomplete or metrics["source"] != "real",
        )

    return finish_bundle(folders[0], out, judge)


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
