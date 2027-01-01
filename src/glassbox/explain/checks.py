"""Check on many cases that the explanations are true: spec section 8.5.

Every check asks the bundle again, or works the result out in another way than the code it checks.
"""

from collections import Counter
from collections.abc import Iterator

import numpy as np
import pandas as pd

from glassbox.config import Language, ReasonTexts
from glassbox.domain import Counterfactual, Explanation, Lane, Outcome, Score
from glassbox.explain.case import explain_case
from glassbox.explain.counterfactuals import payments_to_try
from glassbox.features import build_features, read_latest, winsorise, with_other_latest_month
from glassbox.modeling.bundle import Bundle
from glassbox.policy import decide

CASES = 500
TOLERANCE = 1e-6
_ACTIONABLE = {"PAY_AMT1", "BILL_AMT1", "PAY_0"}  # The bill only falls by what is paid.
_ROWS_AT_ONCE = 10_000

# What can be wrong with one explanation, with the words of the report
CHECKS = {
    "sum": "contributions add up to the score",
    "alternative": "every alternative leads to approval",
    "fields": "only the payment and the delay change, and the features follow",
    "repeat": "the same case gets the same explanation",
    "text": "every reason has a sentence in both languages",
    "none_found": "none is found only where none exists",
}


def check_explanations(
    raw: pd.DataFrame, bundle: Bundle, texts: ReasonTexts, cases: int = CASES, seed: int = 0
) -> dict[str, int]:
    """Explain a sample from all lanes and count what is wrong with it. Returns counts only."""
    counts: Counter[str] = Counter({f"wrong_{name}": 0 for name in CHECKS})
    counts.update({"failed": 0, "cases": 0, "alternatives": 0})
    counts.update(dict.fromkeys(Outcome, 0))
    for lane in Lane:
        counts.update({lane: 0, f"{lane}_with_alternative": 0})
    for number, score, lane in _sample(raw, bundle, cases, seed):
        case = raw.iloc[[number]]
        explanation = explain_case(case, bundle, score, lane)
        wrong = find_faults(case, bundle, texts, score, lane, explanation)
        counts.update(f"wrong_{name}" for name in wrong)
        counts.update([lane, explanation.outcome, "cases"])
        counts["failed"] += bool(wrong)
        counts["alternatives"] += len(explanation.alternatives)
        counts[f"{lane}_with_alternative"] += explanation.outcome is Outcome.FOUND
    return {str(name): number for name, number in counts.items()}


def find_faults(
    raw: pd.DataFrame,
    bundle: Bundle,
    texts: ReasonTexts,
    score: Score,
    lane: Lane,
    explanation: Explanation,
) -> set[str]:
    """Return the names of the checks that one explanation fails."""
    changes = explanation.alternatives
    passed = {
        "sum": _adds_up(raw, bundle, score, explanation),
        "alternative": all(_leads_to_approval(_change(raw, one), bundle) for one in changes),
        "fields": all(_changes_what_it_may(raw, one, bundle) for one in changes),
        "repeat": explain_case(raw.copy(), bundle, score, lane) == explanation,
        "text": all(
            texts.sentence(reason, language).strip()
            for reason in explanation.reasons
            for language in Language
        ),
        "none_found": _nothing_was_missed(raw, bundle, lane, explanation),
    }
    return {name for name, result in passed.items() if not result}


def _sample(
    raw: pd.DataFrame, bundle: Bundle, cases: int, seed: int
) -> Iterator[tuple[int, Score, Lane]]:
    """Take a third from each lane. A lane that is too small leaves its places to the others."""
    probabilities, flags = bundle.score(raw)
    lanes = [
        decide(float(probability), found, bundle.policy)
        for probability, found in zip(probabilities, flags, strict=True)
    ]
    order = np.random.default_rng(seed).permutation(len(raw))
    by_lane = {lane: [int(n) for n in order if lanes[n] is lane] for lane in Lane}
    share = cases // len(Lane)
    first = [number for members in by_lane.values() for number in members[:share]]
    rest = [number for members in by_lane.values() for number in members[share:]]
    for number in [*first, *rest][:cases]:
        score = Score(
            probability=float(probabilities[number]),
            bundle_id=bundle.manifest.bundle_id,
            flags=flags[number],
        )
        yield number, score, lanes[number]


def _adds_up(raw: pd.DataFrame, bundle: Bundle, score: Score, explanation: Explanation) -> bool:
    """Compare with the raw score, and with the probability that decided the case."""
    model, explained = bundle.model, explanation.contributions
    features = winsorise(build_features(raw, model.registry), model.registry, model.limits)
    [raw_score] = np.asarray(model.booster.predict(features, raw_score=True))
    total = explained.base + sum(explained.by_feature.values())
    [probability] = model.calibrator.apply(np.array([total]))
    return (
        set(explained.by_feature) == set(features.columns)
        and abs(total - raw_score) <= TOLERANCE
        and abs(probability - score.probability) <= TOLERANCE
    )


def _change(raw: pd.DataFrame, change: Counterfactual) -> pd.DataFrame:
    """Write an alternative into the raw columns by hand."""
    changed = raw.astype("float64")
    if change.latest_payment:
        changed["BILL_AMT1"] -= change.latest_payment.to - change.latest_payment.from_
        changed["PAY_AMT1"] = change.latest_payment.to
    if change.months_late:
        changed["PAY_0"] = change.months_late.to
    return changed


def _leads_to_approval(changed: pd.DataFrame, bundle: Bundle) -> bool:
    [probability], [flags] = bundle.score(changed)
    return decide(float(probability), flags, bundle.policy) is Lane.AUTO_APPROVE


def _changes_what_it_may(raw: pd.DataFrame, change: Counterfactual, bundle: Bundle) -> bool:
    """Look at the row that the search scored, and at features that must follow or must not."""
    payment, bill, _, months = read_latest(raw)
    to_payment = change.latest_payment.to if change.latest_payment else payment
    to_months = change.months_late.to if change.months_late else months
    if change.latest_payment and change.latest_payment.from_ != payment:
        return False
    if change.months_late and change.months_late.from_ != months:
        return False
    searched = with_other_latest_month(raw, np.array([to_payment]), np.array([to_months]))
    before = raw.astype("float64").iloc[0]
    after = searched.astype("float64").iloc[0]
    touched = {str(name) for name in before.index if before[name] != after[name]}
    features = build_features(searched, bundle.model.registry).iloc[0]
    present = build_features(raw, bundle.model.registry).iloc[0]
    extra, limit = to_payment - payment, before["LIMIT_BAL"]
    expected = {
        "months_late": to_months,
        "limit_use": (bill - extra) / limit,
        "payment_to_limit": present["payment_to_limit"] + extra / limit,
        "months_late_before": present["months_late_before"],
        "limit_use_before": present["limit_use_before"],
    }
    return (
        touched <= _ACTIONABLE
        and extra >= 0
        and to_months <= months
        and all(abs(features[name] - value) <= TOLERANCE for name, value in expected.items())
    )


def _nothing_was_missed(
    raw: pd.DataFrame, bundle: Bundle, lane: Lane, explanation: Explanation
) -> bool:
    """Try every combination at once, without the shortcuts of the search."""
    if explanation.outcome is Outcome.NOT_NEEDED:
        return lane is Lane.AUTO_APPROVE
    if explanation.outcome is not Outcome.NONE_FOUND:
        # Out of time claims nothing. A search that broke down is counted as a fault.
        return explanation.outcome is not Outcome.UNAVAILABLE
    payment, bill, bill_before, months_late = read_latest(raw)
    payments = payments_to_try(payment, bill, bill_before)
    delays = np.arange(0.0, months_late + 1)
    grid = np.array([(paid, months) for months in delays for paid in payments])
    for start in range(0, len(grid), _ROWS_AT_ONCE):
        block = grid[start : start + _ROWS_AT_ONCE]
        probabilities, flags = bundle.score(with_other_latest_month(raw, block[:, 0], block[:, 1]))
        unflagged = np.array([not found for found in flags])
        if (unflagged & (probabilities < bundle.policy.t_low)).any():
            return False
    return True
