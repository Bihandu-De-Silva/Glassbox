"""Write the published results from the metrics of a bundle, so that no number is typed by hand.

Everything here is an aggregate. The files are committed, and a test compares them.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from glassbox.domain import FairnessReport
from glassbox.explain.checks import CHECKS
from glassbox.fairness.published import FAIRNESS_FILE, PublishedFairness
from glassbox.modeling.bundle import load_bundle
from glassbox.promotion import REJECTED_FILE

METRICS_FILE = "model_metrics.json"
PRICE_FILE = "price_of_restraint.json"
CHART_FILE = "reliability.svg"
DICE_FILE = "dice_comparison.json"
CARD_FILE = "model_card.md"
_METRICS = (
    ("roc_auc", "ROC-AUC", ".3f"),
    ("pr_auc", "PR-AUC", ".3f"),
    ("brier_score", "Brier score", ".4f"),
    ("log_loss", "Log loss", ".4f"),
    ("calibration_error", "Calibration error", ".4f"),
    ("expected_profit", "Expected profit", ".4f"),
    ("approval_rate", "Approved below break-even", ".1%"),
    ("default_rate_among_approved", "Default rate among these", ".1%"),
)
_CALIBRATION = ("calibration_error", "brier_score", "log_loss")
_LANES = {
    "auto_approve": "Approved automatically",
    "borderline": "Borderline",
    "decline_proposed": "Proposed for decline",
}


def write_report(folder: Path, docs: Path) -> list[Path]:
    """Copy the results into the documentation and draw and fill in what is made from them.

    `folder` is a promoted bundle, or a run whose candidate the gates refused. Both are published.
    """
    metrics, fairness = _judged_model(folder)
    metrics["fairness_sha256"] = fairness.sha256
    files = {
        METRICS_FILE: json.dumps(metrics, indent=2, sort_keys=True) + "\n",
        FAIRNESS_FILE: json.dumps(fairness.model_dump(mode="json"), indent=2, sort_keys=True)
        + "\n",
        CHART_FILE: draw_reliability(metrics["reliability"]),
    }
    if (docs / CARD_FILE).exists():
        prices = json.loads((docs / PRICE_FILE).read_text(encoding="utf-8"))
        card = (docs / CARD_FILE).read_text(encoding="utf-8")
        files[CARD_FILE] = fill_card(card, metrics, prices)
    for name, text in files.items():
        (docs / name).write_text(text, encoding="utf-8", newline="\n")
    return [docs / name for name in files]


def _judged_model(folder: Path) -> tuple[dict[str, Any], PublishedFairness]:
    """Read the metrics of a model and what the gates said about it."""
    rejected = folder / REJECTED_FILE
    if promoted := not rejected.exists():
        bundle = load_bundle(folder)
        if bundle.manifest.promotion is None or bundle.fairness is None:
            raise ValueError("only a model that `glassbox model promote` has judged is published")
        checked: Mapping[str, int] = bundle.manifest.promotion.explanation_checks
        report = bundle.fairness
    else:
        [folder] = [path for path in folder.iterdir() if path.is_dir()]
        bundle = load_bundle(folder)
        found = json.loads(rejected.read_bytes())
        checked = found["explanation_checks"]
        report = FairnessReport.model_validate(found["fairness"])
    metrics = json.loads((folder / "metrics.json").read_bytes())
    metrics["model_sha256"] = bundle.manifest.files["model.txt"]
    metrics["explanations"] = dict(checked)
    return metrics, PublishedFairness(promoted=promoted, report=report)


def fill_card(card: str, metrics: Mapping[str, Any], prices: Mapping[str, Any]) -> str:
    """Replace every table of the model card. The text around them is written by hand."""
    if prices["candidate_model_sha256"] != metrics["model_sha256"]:
        raise ValueError(f"{PRICE_FILE} belongs to another model. Run `glassbox model benchmark`")
    tables = {
        "ladder": _ladder(metrics, prices),
        "restraint": _restraint(prices),
        "latest_status": _latest_status(prices),
        "calibration": _calibration(metrics),
        "reliability": _reliability(metrics),
        "lanes": _lanes(metrics),
        "sensitivity": _sensitivity(metrics),
        "explanations": _explanations(metrics["explanations"]),
        "alternatives": _alternatives(metrics["explanations"]),
    }
    for name, table in tables.items():
        begin, end = f"<!-- table: {name} -->\n", f"<!-- end: {name} -->"
        if card.count(begin) != 1 or card.count(end) != 1:
            raise ValueError(f"{CARD_FILE}: needs one place for the table {name}")
        before, rest = card.split(begin)
        card = before + begin + table + end + rest.split(end)[1]
    return card


def _ladder(metrics: Mapping[str, Any], prices: Mapping[str, Any]) -> str:
    steps = {**metrics["ladder"], "unrestricted": prices["benchmarks"]["unrestricted"]["metrics"]}
    order = ("constant", "logistic_regression", "lightgbm", "unrestricted")
    rows = [
        [label, *(_interval(steps[step].get(metric), form) for step in order)]
        for metric, label, form in _METRICS
    ]
    return _table(
        ["Metric", "Constant", "Logistic regression", "**LightGBM (candidate)**", "Unrestricted"],
        rows,
    )


def _restraint(prices: Mapping[str, Any]) -> str:
    labels = {
        "unrestricted": "Every column, no directions",
        "same_features_free_directions": "Same features, no directions",
        "same_features_free_limit_use": "Same features, no direction for limit use",
    }
    rows = [
        [
            label,
            *(
                _interval(prices["benchmarks"][name]["minus_candidate"][metric], "+.4f")
                for metric in ("roc_auc", "pr_auc", "expected_profit")
            ),
        ]
        for name, label in labels.items()
    ]
    return _table(["Model without the rule", "ROC-AUC", "PR-AUC", "Expected profit"], rows)


def _latest_status(prices: Mapping[str, Any]) -> str:
    found = prices["benchmarks"]["without_latest_status"]
    return _table(
        ["Metric", "Without it", "Minus the candidate"],
        [
            [label, f"{found['metrics'][metric]['value']:{form}}", _difference(found, metric, form)]
            for metric, label, form in _METRICS
        ],
    )


def _difference(found: Mapping[str, Any], metric: str, form: str) -> str:
    return _interval(found["minus_candidate"][metric], f"+{form}")


def _calibration(metrics: Mapping[str, Any]) -> str:
    rows = [
        [
            name,
            *(f"{found['metrics'][metric]['value']:.4f}" for metric in _CALIBRATION),
            f"{found['distinct_scores']:,}",
        ]
        for name, found in sorted(metrics["calibration"].items())
    ]
    return _table(["Method", "Error", "Brier score", "Log loss", "Distinct scores"], rows)


def _reliability(metrics: Mapping[str, Any]) -> str:
    rows = [
        [f"{one['rows']}", f"{one['predicted']:.1%}", _interval(one["observed"], ".1%")]
        for one in metrics["reliability"]
    ]
    return _table(["Customers", "Predicted", "Observed"], rows)


def _lanes(metrics: Mapping[str, Any]) -> str:
    rows = [
        [
            label,
            f"{metrics['lanes'][lane]['share']:.1%}",
            _interval(metrics["lanes"][lane]["default_rate"], ".1%"),
        ]
        for lane, label in _LANES.items()
    ]
    return _table(["Lane", "Share of cases", "Default rate"], rows)


def _sensitivity(metrics: Mapping[str, Any]) -> str:
    rows = [
        [
            f"{row['margin']:.0%}",
            f"{row['loss_given_default']:.0%}",
            f"{row['break_even']:.3f}",
            f"{row['t_low']:.3f} to {row['t_high']:.3f}",
            *(f"{row['shares'][lane]:.0%}" for lane in _LANES),
            _interval(row["default_rate_among_approved"], ".1%"),
        ]
        for row in metrics["sensitivity"]
    ]
    return _table(
        [
            "Assumed margin",
            "Assumed loss",
            "Break-even",
            "Thresholds",
            *_LANES.values(),
            "Default rate among approved",
        ],
        rows,
    )


def _explanations(checked: Mapping[str, int]) -> str:
    rows = [
        [text[0].upper() + text[1:], f"{checked['cases'] - checked[f'wrong_{name}']:,}"]
        for name, text in CHECKS.items()
    ]
    return _table(["Check", f"Passed, of {checked['cases']:,} cases"], rows)


def _alternatives(checked: Mapping[str, int]) -> str:
    rows = [
        [label, str(checked[lane]), str(found), f"{found / checked[lane]:.0%}"]
        for lane, label in _LANES.items()
        if lane != "auto_approve"
        for found in [checked[f"{lane}_with_alternative"]]
    ]
    return _table(["Lane", "Cases", "With an alternative", "Share"], rows)


def _interval(found: Mapping[str, float] | None, form: str) -> str:
    if found is None:
        return "none"
    return f"{found['value']:{form}} ({found['low']:{form}} to {found['high']:{form}})"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "".join(f"| {' | '.join(line)} |\n" for line in lines)


def write_results(results: Mapping[str, Any], file: Path) -> Path:
    """Write the aggregates of one comparison."""
    text = json.dumps(results, indent=2, sort_keys=True) + "\n"
    file.write_text(text, encoding="utf-8", newline="\n")
    return file


def draw_reliability(bins: Sequence[Mapping[str, Any]]) -> str:
    """Draw the predicted against the observed default rate as an SVG image."""
    left, top, size, highest = 64, 64, 360, 0.8

    def x(value: float) -> str:
        return f"{left + size * value / highest:.1f}"

    def y(value: float) -> str:
        return f"{top + size * (1 - value / highest):.1f}"

    marks = []
    for step in range(5):
        value = step * highest / 4
        marks.append(
            f'<line x1="{left}" x2="{left + size}" y1="{y(value)}" y2="{y(value)}" '
            f'stroke="#e5e5e5"/>\n'
            f'<text x="{left - 8}" y="{float(y(value)) + 4:.1f}" text-anchor="end">'
            f"{value:.0%}</text>\n"
            f'<text x="{x(value)}" y="{top + size + 20}" text-anchor="middle">{value:.0%}</text>'
        )
    marks.append(
        f'<line x1="{x(0)}" y1="{y(0)}" x2="{x(highest)}" y2="{y(highest)}" stroke="#666666" '
        f'stroke-dasharray="4 4"/>\n'
        f'<text x="{x(0.6)}" y="{float(y(0.6)) - 12:.1f}" text-anchor="end">'
        "Predicted equals observed</text>"
    )
    for one in bins:
        middle, observed = x(one["predicted"]), one["observed"]
        marks.append(
            f'<line x1="{middle}" x2="{middle}" y1="{y(observed["low"])}" '
            f'y2="{y(min(observed["high"], highest))}" stroke="#257de0" stroke-width="2"/>\n'
            f'<circle cx="{middle}" cy="{y(observed["value"])}" r="5" fill="#257de0" '
            f'stroke="#ffffff" stroke-width="2"/>'
        )
    width, height = left + size + 32, top + size + 56
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" font-family="system-ui, sans-serif" font-size="12" '
        'fill="#666666" role="img" aria-labelledby="title">\n'
        '<title id="title">Predicted and observed default rate in ten groups</title>\n'
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>\n'
        '<text x="16" y="24" font-size="15" font-weight="600" fill="#191919">'
        "Predicted and observed default rate</text>\n"
        '<text x="16" y="44">Ten groups of customers; the lines are 95% intervals</text>\n'
        + "\n".join(marks)
        + f'\n<text x="{left + size / 2}" y="{height - 12}" text-anchor="middle">'
        "Predicted default rate</text>\n"
        f'<text transform="translate(16 {top + size / 2}) rotate(-90)" text-anchor="middle">'
        "Observed default rate</text>\n</svg>\n"
    )
