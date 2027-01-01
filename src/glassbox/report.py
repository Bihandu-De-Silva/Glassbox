"""Write the published results from the metrics of a bundle, so that no number is typed by hand.

Everything here is an aggregate. The files are committed, and a test compares them.
"""

import json
from collections.abc import Mapping, Sequence
from math import ceil, floor
from pathlib import Path
from typing import Any

from glassbox.domain import FairnessReport
from glassbox.explain.checks import CHECKS
from glassbox.fairness.mitigation import BASELINE, OPTIONS
from glassbox.fairness.published import FAIRNESS_FILE, PublishedFairness
from glassbox.fairness_report import (
    GROUPS_CHART,
    REPORT_FILE,
    draw_groups,
    summary_table,
    write_fairness,
)
from glassbox.modeling.bundle import load_bundle
from glassbox.promotion import REJECTED_FILE

METRICS_FILE = "model_metrics.json"
PRICE_FILE = "price_of_restraint.json"
CHART_FILE = "reliability.svg"
DICE_FILE = "dice_comparison.json"
CARD_FILE = "model_card.md"
MITIGATION_FILE = "mitigation.json"
MITIGATION_CHART = "mitigation.svg"
MITIGATION_RECORD = "adr/020-keep-the-model-and-the-limits.md"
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
        REPORT_FILE: write_fairness(fairness),
        GROUPS_CHART: draw_groups(fairness.report),
    }
    if (docs / CARD_FILE).exists():
        prices = json.loads((docs / PRICE_FILE).read_text(encoding="utf-8"))
        card = (docs / CARD_FILE).read_text(encoding="utf-8")
        files[CARD_FILE] = fill_card(card, metrics, prices, fairness.report)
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


def fill_card(
    card: str, metrics: Mapping[str, Any], prices: Mapping[str, Any], fairness: FairnessReport
) -> str:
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
        "fairness": summary_table(fairness),
        "alternatives": _alternatives(metrics["explanations"]),
    }
    return fill_tables(card, tables, CARD_FILE)


def fill_tables(text: str, tables: Mapping[str, str], file: str) -> str:
    """Put each table between its two marks. The text around them stays."""
    for name, table in tables.items():
        begin, end = f"<!-- table: {name} -->\n", f"<!-- end: {name} -->"
        if text.count(begin) != 1 or text.count(end) != 1:
            raise ValueError(f"{file}: needs one place for the table {name}")
        before, rest = text.split(begin)
        text = before + begin + table + end + rest.split(end)[1]
    return text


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


def write_mitigations(study: Mapping[str, Any], docs: Path) -> list[Path]:
    """Write the study of ways to reduce unfairness, its chart and the table in its record."""
    files = [write_results(study, docs / MITIGATION_FILE), docs / MITIGATION_CHART]
    files[1].write_text(draw_mitigations(study), encoding="utf-8", newline="\n")
    record = docs / MITIGATION_RECORD
    if record.exists():
        text = fill_tables(
            record.read_text(encoding="utf-8"), mitigation_tables(study), record.name
        )
        record.write_text(text, encoding="utf-8", newline="\n")
        files.append(record)
    return files


def mitigation_tables(study: Mapping[str, Any]) -> dict[str, str]:
    """Describe every option, with what it gains and what it costs."""
    rows = []
    for name, option in OPTIONS.items():
        found = study["options"][name]
        gap = found["gaps"]["gender_and_age"]
        rows.append(
            [
                option.title,
                _interval(gap and gap["difference"], ".3f"),
                "" if name == BASELINE else _interval(found["gap_minus_baseline"], "+.3f"),
                _interval(found["expected_profit"], ".4f"),
                "" if name == BASELINE else _interval(found["profit_minus_baseline"], "+.4f"),
                option.needs_groups,
                "**No**" if option.obstacle else "Yes",
            ]
        )
    head = ["Option", "Gap", "Change", "Expected profit", "Change"]
    return {"mitigation": _table([*head, "Needs gender or age", "Usable"], rows)}


def draw_mitigations(study: Mapping[str, Any]) -> str:
    """Draw the gap against the profit. Every point has its name beside it."""
    left, top, width, height = 64, 88, 560, 300
    shown = [
        (option, found["gaps"]["gender_and_age"]["difference"], found["expected_profit"])
        for name, option in OPTIONS.items()
        for found in [study["options"][name]]
        if found["gaps"]["gender_and_age"]
    ]
    gaps = [value for _, gap, _ in shown for value in gap.values()] + [0, study["limit"]]
    x_step, y_step = 0.05, 0.01
    profits = [value for *_, profit in shown for value in profit.values()] + [0, y_step]
    x_low, x_high = floor(min(gaps) / x_step), ceil(max(gaps) / x_step)
    y_low, y_high = floor(min(profits) / y_step), ceil(max(profits) / y_step)

    def x(value: float) -> float:
        return round(left + width * (value / x_step - x_low) / (x_high - x_low), 1)

    def y(value: float) -> float:
        return round(top + height * (y_high - value / y_step) / (y_high - y_low), 1)

    marks = []
    for step in range(y_low, y_high + 1):
        at = y(step * y_step)
        marks.append(
            f'<line x1="{left}" x2="{left + width}" y1="{at}" y2="{at}" stroke="#e5e5e5"/>\n'
            f'<text x="{left - 8}" y="{at + 4:.1f}" text-anchor="end">{step * y_step:.2f}</text>'
        )
    marks += [
        f'<text x="{x(step * x_step)}" y="{top + height + 20}" text-anchor="middle">'
        f"{step * x_step * 100:.0f}</text>"
        for step in range(x_low, x_high + 1)
    ]
    limit = x(study["limit"])
    marks.append(
        f'<line x1="{limit}" x2="{limit}" y1="{top}" y2="{top + height}" stroke="#666666" '
        f'stroke-dasharray="4 4"/>\n<text x="{limit}" y="{top - 8}" text-anchor="middle">'
        "Limit</text>"
    )
    for _, gap, profit in shown:  # Below all points
        across, up = x(gap["value"]), y(profit["value"])
        marks.append(
            f'<path d="M{x(gap["low"])} {up}H{x(gap["high"])}M{across} {y(profit["low"])}'
            f'V{y(profit["high"])}" stroke="#257de0" stroke-opacity="0.35" fill="none"/>'
        )
    for number, (option, gap, profit) in enumerate(shown, start=1):
        across, up = x(gap["value"]), y(profit["value"])
        inside, ring = ("#ffffff", "#257de0") if option.obstacle else ("#257de0", "#ffffff")
        marks.append(
            f'<circle cx="{across}" cy="{up}" r="6" fill="{inside}" stroke="{ring}" '
            f'stroke-width="2"/>\n<text x="{across + 6}" y="{up - 9:.1f}" fill="#191919" '
            f'font-weight="600">{number}</text>'
        )
    below = top + height + 72
    for number, (option, *_) in enumerate(shown, start=1):
        note = " (hollow: must not be used)" if option.obstacle else ""
        marks.append(
            f'<text x="{left}" y="{below + 18 * number}">{number}  {option.title}{note}</text>'
        )
    total_width, total_height = left + width + 32, below + 18 * len(shown) + 16
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_width} {total_height}" '
        f'width="{total_width}" height="{total_height}" font-family="system-ui, sans-serif" '
        'font-size="12" fill="#666666" role="img" aria-labelledby="title">\n'
        '<title id="title">Largest gap between groups and expected profit of each option</title>\n'
        f'<rect width="{total_width}" height="{total_height}" fill="#ffffff"/>\n'
        '<text x="16" y="24" font-size="15" font-weight="600" fill="#191919">'
        "What each option gains and costs</text>\n"
        '<text x="16" y="44">Further left is more equal, further up earns more. '
        "The lines are 95% intervals</text>\n"
        + "\n".join(marks)
        + f'\n<text x="{left + width / 2}" y="{top + height + 44}" text-anchor="middle">'
        "Largest gap in approval among customers who repaid, in percentage points</text>\n"
        f'<text transform="translate(16 {top + height / 2}) rotate(-90)" text-anchor="middle">'
        "Expected profit</text>\n</svg>\n"
    )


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
