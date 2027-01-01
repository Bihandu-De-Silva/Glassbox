"""The fairness report in the repository, and the check that it is complete and unchanged.

CI has no real data, so it cannot repeat the measurement. It can check that the published report
belongs to the published model, that nobody edited it by hand, that its verdicts follow from its
numbers and the committed limits, and that no refused model is called promoted.
"""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from glassbox.config import FairnessLimits
from glassbox.domain import Check, FairnessReport, GateResult
from glassbox.domain.base import DomainModel
from glassbox.fairness.gate import checks_of, result_of

FAIRNESS_FILE = "fairness.json"


class PublishedFairness(DomainModel):
    """What the gate said about the published model, and what followed from it."""

    promoted: bool
    report: FairnessReport

    @property
    def sha256(self) -> str:
        """Hash the content and not the file, so that its layout does not matter."""
        content = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(content.encode()).hexdigest()


def find_problems(docs: Path, metrics: Mapping[str, Any], limits: FairnessLimits) -> list[str]:
    """Return what is wrong with the published report. `metrics` are those of the model."""
    try:
        published = PublishedFairness.model_validate_json((docs / FAIRNESS_FILE).read_bytes())
    except (FileNotFoundError, ValidationError) as error:
        return [f"{FAIRNESS_FILE} is missing or incomplete: {error}"]
    report = published.report
    problems = []
    if published.sha256 != metrics["fairness_sha256"]:
        problems.append("the report was changed after it was written")
    if report.measurement.model_sha256 != metrics["model_sha256"]:
        problems.append("the report belongs to another model")
    if report.limits != limits.model_dump():
        problems.append("the report was judged by other limits than the committed ones")
    if _expected(report, limits) != report.checks:
        problems.append("the verdicts do not follow from the numbers and the limits")
    if published.promoted and report.result in (GateResult.FAILED, GateResult.NOT_EVALUATED):
        exceeded = "; ".join(str(check) for check in report.having(report.result))
        problems.append(f"the model is called promoted, but the gate did not pass: {exceeded}")
    return problems


def _expected(report: FairnessReport, limits: FairnessLimits) -> tuple[object, ...]:
    """Judge the measured numbers again."""
    checks = []
    for comparison in report.measurement.comparisons:
        checks += checks_of(comparison, limits)
        # The difference to the active model cannot be measured again, but judged again.
        for check in report.checks:
            if check.check is not Check.REGRESSION or check.value is None:
                continue
            if check.attribute is comparison.attribute:
                limit = limits.max_regression_vs_active
                result = result_of(check.check, check.value, limit)
                checks.append(check.model_copy(update={"limit": limit, "result": result}))
    return tuple(checks)
