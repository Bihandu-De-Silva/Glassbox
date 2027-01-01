"""Write the published results from the metrics of a bundle, so that no number is typed by hand.

Everything here is an aggregate. The files are committed, and a test compares them.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

METRICS_FILE = "model_metrics.json"
PRICE_FILE = "price_of_restraint.json"
CHART_FILE = "reliability.svg"


def write_report(bundle: Path, docs: Path) -> list[Path]:
    """Copy the metrics into the documentation and draw what is made from them."""
    metrics = json.loads((bundle / "metrics.json").read_text(encoding="utf-8"))
    files = {
        METRICS_FILE: json.dumps(metrics, indent=2, sort_keys=True) + "\n",
        CHART_FILE: draw_reliability(metrics["reliability"]),
    }
    for name, text in files.items():
        (docs / name).write_text(text, encoding="utf-8", newline="\n")
    return [docs / name for name in files]


def write_price(prices: Mapping[str, Any], docs: Path) -> Path:
    """Write what the models that ignore the rules achieve beside the candidate."""
    path = docs / PRICE_FILE
    path.write_text(
        json.dumps(prices, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return path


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
