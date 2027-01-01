"""Write the fairness report from what the gate measured, so that no number is typed by hand.

The report opens with the main finding, whatever it is. Every group and every metric is shown, and
nothing is added up to a single score.
"""

from collections.abc import Sequence

from glassbox.domain import (
    Attribute,
    Check,
    Comparison,
    FairnessCheck,
    FairnessReport,
    GateResult,
    Group,
    GroupMetric,
    Interval,
)
from glassbox.fairness.published import PublishedFairness

REPORT_FILE = "fairness_report.md"
GROUPS_CHART = "fairness_groups.svg"
_ATTRIBUTES = {
    Attribute.GENDER: "Gender",
    Attribute.AGE: "Age",
    Attribute.GENDER_AND_AGE: "Gender and age together",
}
_METRICS = {
    GroupMetric.APPROVAL_AMONG_REPAID: "Approved among those who repaid",
    GroupMetric.CALIBRATION_GAP: "Predicted minus observed risk",
    GroupMetric.APPROVAL_RATE: "Approved",
    GroupMetric.DEFAULT_RATE_AMONG_APPROVED: "Defaulted among approved",
    GroupMetric.REVIEW_SHARE: "Sent to a person",
}
_CHECKS = {
    Check.EQUAL_OPPORTUNITY: "Gap in approval among those who repaid",
    Check.CALIBRATION: "Predicted minus observed risk",
    Check.REGRESSION: "Gap compared with the active model",
    Check.APPROVAL_RATIO: "Ratio of approval rates",
}
_VERDICTS = {
    GateResult.PASSED: "Passed",
    GateResult.WARNING: "Passed with a warning",
    GateResult.FAILED: "**Failed**",
    GateResult.NOT_EVALUATED: "Not evaluated",
}


def write_fairness(published: PublishedFairness) -> str:
    """Return the whole report as Markdown."""
    report = published.report
    measured = report.measurement
    people = "customers" if measured.source == "real" else "**invented** customers"
    too_few = ", ".join(f"{count:,} are {name}" for name, count in measured.too_few.items())
    parts = [
        "# Fairness report\n",
        f"**{main_finding(report)}**\n",
        f"This page shows how the model treats men and women, three age groups, and both "
        f"together. It was measured on the {measured.rows:,} {people} of the "
        f"`{measured.measured_on}` split, on which nothing was trained. `glassbox model report` "
        "writes it from [fairness.json](fairness.json). Change neither by hand.\n",
        "## Result\n",
        _outcome(published),
        _checks(report),
        "A value fails when it is beyond its limit. It passes with a warning when only its "
        "interval is. All intervals hold 95% of the values in resampled data, so they show what "
        "chance alone could change.\n",
        "## Groups\n",
        f"![Share of the customers who repaid that each group gets approved]({GROUPS_CHART})\n",
        f"{_describe(report)} The tables hold every number of the chart.\n",
        '"Approved" means that the predicted risk lies below break-even '
        f"({measured.break_even:.3f}), before any person looks at the case.\n",
    ]
    for comparison in measured.comparisons:
        parts += [f"### {_ATTRIBUTES[comparison.attribute]}\n", _groups(comparison)]
        parts += [_differences(comparison)]
    parts += [
        f"Of the customers in the last age group, {too_few}. That is too few to measure alone, so "
        "nothing here says how they are treated.\n",
        _ABOUT,
    ]
    return "\n".join(parts)


def main_finding(report: FairnessReport) -> str:
    """Say in one sentence what matters most, good or bad."""
    found = [
        (comparison.differences[GroupMetric.APPROVAL_AMONG_REPAID], comparison)
        for comparison in report.measurement.comparisons
        if GroupMetric.APPROVAL_AMONG_REPAID in comparison.differences
    ]
    if not found:
        return "The groups are too small to say whether the model treats them equally."
    gap, comparison = max(found, key=lambda one: one[0].difference.value)
    limit = report.limits["equal_opportunity_difference_max"] * 100
    shares = f"{_primary(comparison, gap.lowest)} of the {gap.lowest}"
    others = f"{_primary(comparison, gap.highest)} of the {gap.highest}"
    points = f"{gap.difference.value * 100:.1f} points"
    if gap.difference.value > limit / 100:
        opening, end = "The model does not treat all groups equally enough", "are allowed"
    elif report.result is GateResult.FAILED:
        opening, end = "The model fails another check, although this gap is allowed", "are allowed"
    else:
        opening, end = "The largest gap between groups is within the limit", "are allowed"
    return (
        f"{opening}: of the customers who repaid, it would approve {shares} and {others}, a gap "
        f"of {points} where {limit:.0f} {end}."
    )


def _primary(comparison: Comparison, name: str) -> str:
    [group] = [one for one in comparison.groups if one.name == name]
    metrics = group.metrics or {}
    return f"{metrics[GroupMetric.APPROVAL_AMONG_REPAID].value:.1%}"


def _outcome(published: PublishedFairness) -> str:
    result = published.report.result
    if published.promoted:
        if result is GateResult.NOT_EVALUATED:
            return "Not every comparison was possible, so the model is for demo use only.\n"
        return "The model passed the gate and was promoted. Its warnings had to be answered.\n"
    if result is GateResult.FAILED:
        return (
            "**The gate refused the model.** It was not promoted, and the service does not accept "
            "it. The limits were written before this result was known, and stay "
            "([ADR-020](adr/020-keep-the-model-and-the-limits.md) says why, and what else was "
            "tried).\n"
        )
    return "Another gate refused the model. It was not promoted.\n"


def _checks(report: FairnessReport) -> str:
    order = (GateResult.FAILED, GateResult.NOT_EVALUATED, GateResult.WARNING, GateResult.PASSED)
    rows = [
        [
            _CHECKS[check.check],
            " against ".join(check.groups) or f"{_ATTRIBUTES[check.attribute]}: groups too small",
            _interval(check.value, ".3f" if check.check is Check.APPROVAL_RATIO else "+.3f"),
            _limit(check),
            _VERDICTS[check.result],
        ]
        for result in order  # What went wrong comes first.
        for check in sorted(report.having(result), key=lambda one: list(Check).index(one.check))
    ]
    return _table(["Check", "Groups", "Value", "Limit", "Result"], rows)


def _limit(check: FairnessCheck) -> str:
    match check.check:
        case Check.APPROVAL_RATIO:
            return f"warns below {check.limit:.2f}"
        case Check.CALIBRATION:
            return f"±{check.limit:.2f}"
        case _:
            return f"{check.limit:.2f}"


def _groups(comparison: Comparison) -> str:
    rows = [
        [group.name, f"{group.rows:,}", *(_shown(group, metric) for metric in _METRICS)]
        for group in comparison.groups
    ]
    return _table(["Group", "Customers", *_METRICS.values()], rows)


def _shown(group: Group, metric: GroupMetric) -> str:
    if group.metrics is None:
        return "too few people"
    return _percent(group.metrics.get(metric), "+" if metric is GroupMetric.CALIBRATION_GAP else "")


def _differences(comparison: Comparison) -> str:
    if not comparison.differences:
        return "Fewer than two groups are large enough, so nothing is compared.\n"
    rows = [
        [label, found.highest, found.lowest, _points(found.difference)]
        for metric, label in _METRICS.items()
        if (found := comparison.differences.get(metric))
    ]
    text = _table(["Largest difference", "Highest", "Lowest", "Percentage points"], rows)
    ratio = _interval(comparison.approval_ratio, ".2f")
    return f"{text}\nThe lowest approval rate, as a share of the highest one: {ratio}.\n"


def _describe(report: FairnessReport) -> str:
    """Say in words what the chart shows."""
    sentences = []
    for comparison in report.measurement.comparisons:
        if found := comparison.differences.get(GroupMetric.APPROVAL_AMONG_REPAID):
            sentences.append(
                f"{_ATTRIBUTES[comparison.attribute]}: from {_primary(comparison, found.lowest)} "
                f"({found.lowest}) to {_primary(comparison, found.highest)} ({found.highest})."
            )
    return " ".join(sentences) or "No group is large enough to be shown."


def draw_groups(report: FairnessReport) -> str:
    """Draw the primary metric of every group, with its interval."""
    left, top, width, row = 176, 72, 440, 24
    marks: list[str] = []
    y = top

    def x(share: float) -> float:
        return round(left + width * share, 1)

    for comparison in report.measurement.comparisons:
        marks.append(
            f'<text x="16" y="{y + 16}" font-weight="600" fill="#191919">'
            f"{_ATTRIBUTES[comparison.attribute]}</text>"
        )
        y += row
        for group in comparison.groups:
            middle = y + row / 2
            marks.append(f'<text x="16" y="{middle + 4}">{group.name}</text>')
            found = (group.metrics or {}).get(GroupMetric.APPROVAL_AMONG_REPAID)
            if found is None:
                marks.append(f'<text x="{left}" y="{middle + 4}">too few people</text>')
            else:
                marks.append(
                    f'<line x1="{x(found.low)}" x2="{x(found.high)}" y1="{middle}" y2="{middle}" '
                    f'stroke="#257de0" stroke-width="2"/>\n<circle cx="{x(found.value)}" '
                    f'cy="{middle}" r="5" fill="#257de0" stroke="#ffffff" stroke-width="2"/>\n'
                    f'<text x="{left + width + 16}" y="{middle + 4}">{found.value:.1%}</text>'
                )
            y += row
        y += 12
    grid = [
        f'<line x1="{x(step / 4)}" x2="{x(step / 4)}" y1="{top}" y2="{y}" stroke="#e5e5e5"/>\n'
        f'<text x="{x(step / 4)}" y="{y + 18}" text-anchor="middle">{step / 4:.0%}</text>'
        for step in range(5)
    ]
    total_width, height = left + width + 72, y + 32
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_width} {height}" '
        f'width="{total_width}" height="{height}" font-family="system-ui, sans-serif" '
        'font-size="12" fill="#666666" role="img" aria-labelledby="title">\n'
        '<title id="title">Approved among the customers who repaid, by group</title>\n'
        f'<rect width="{total_width}" height="{height}" fill="#ffffff"/>\n'
        '<text x="16" y="24" font-size="15" font-weight="600" fill="#191919">'
        "Approved among the customers who repaid</text>\n"
        '<text x="16" y="44">Equal treatment would put all dots of a block in one line. '
        "The lines are 95% intervals</text>\n" + "\n".join([*grid, *marks]) + "\n</svg>\n"
    )


def summary_table(report: FairnessReport) -> str:
    """Return the largest gap of each attribute, for the model card."""
    limit = report.limits["equal_opportunity_difference_max"]
    rows = []
    for comparison in report.measurement.comparisons:
        found = comparison.differences.get(GroupMetric.APPROVAL_AMONG_REPAID)
        rows.append(
            [
                _ATTRIBUTES[comparison.attribute],
                found.lowest if found else "too few people",
                found.highest if found else "too few people",
                _points(found.difference if found else None),
                f"{limit * 100:.0f}",
            ]
        )
    head = ["Groups by", "Lowest approval", "Highest approval", "Gap in points", "Limit"]
    return _table(head, rows)


def _percent(found: Interval | None, sign: str) -> str:
    return _interval(found, f"{sign}.1%")


def _points(found: Interval | None) -> str:
    if found is None:
        return "none"
    return f"{found.value * 100:.1f} ({found.low * 100:.1f} to {found.high * 100:.1f})"


def _interval(found: Interval | None, form: str) -> str:
    if found is None:
        return "none"
    return f"{found.value:{form}} ({found.low:{form}} to {found.high:{form}})"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "".join(f"| {' | '.join(line)} |\n" for line in lines)


_ABOUT = """\
## How to read this

**The main question is whether people who would repay get the same chance in every group** (equal \
opportunity). The harm that weighs most here is refusing somebody who would have repaid. This is a \
choice ([ADR-007](adr/007-equal-opportunity-as-primary-metric.md)), and it leaves things out:

- It says nothing about people who did not repay. A group can be approved at a higher risk, which \
costs the lender money and may harm these customers. That is why the defaults among the approved \
are shown.
- It does not ask for equal approval rates. When more people of one group default, fewer of it are \
approved, and this metric calls that fair. Somebody may reasonably disagree.
- When groups default at different rates, a model cannot in general be equally well calibrated \
and equally generous for all of them. Improving one can make the other worse.

**The ratio of approval rates** has its limit of 0.80 from a rule of thumb of US employment \
practice. It is not a threshold in EU law, so it only ever causes a warning.

**There is no single fairness score.** One number would hide which group is treated worse, and by \
which measure.

## Limits

- **Selective labels.** The outcome is known only for people who already had a card. How people \
who were refused one would have repaid is unknown, and they may have been refused unequally.
- **One lender, one country, 2005.** Nothing here allows a conclusion about applicants in Germany \
or about today.
- **Two genders and three age groups** are all the data allows. Origin, disability, religion and \
other characteristics are not in it, so nothing is known about them.
- **Small groups.** The largest of many gaps tends to look larger than it is. The intervals show \
how much chance could change.
- **The model alone.** A person decides every case that is not approved automatically. Whether \
people treat groups equally is measured apart from this.
- Whoever publishes this report has measured it on a machine that holds the data. CI checks that \
it is complete, unchanged and judged by the committed limits. It cannot repeat the measurement.
"""
