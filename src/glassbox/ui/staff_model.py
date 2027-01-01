"""The active model: how good it is, how it treats groups, and who let it in.

Every chart has a sentence that says what it shows and a table with its numbers. There is no
single score for fairness, and groups that are too small to measure are named as such.
"""

from typing import Any

import streamlit as st

from glassbox.ui import staff_client
from glassbox.ui.staff_client import Comparison, Failed, Fairness, FairnessCheck, Interval, Model
from glassbox.ui.staff_state import Desk
from glassbox.ui.text import NOTHING, format_date, format_decimal, format_number, format_percent

PRIMARY = "approval_among_repaid"
SHARES = (PRIMARY, "approval_rate", "default_rate_among_approved", "review_share")
MEASURES = (
    "roc_auc",
    "pr_auc",
    "calibration_error",
    "brier_score",
    "log_loss",
    "approval_rate",
    "default_rate_among_approved",
)
Spec = dict[str, Any]  # A part of a Vega-Lite chart
NARROWEST = 0.2  # Share of customers that a chart of groups covers at least
_BLUE, _GREY = "#1f5fa8", "#6b6b6b"


def show_model(desk: Desk) -> None:
    text = desk.text
    st.header(text["model.heading"])
    model = desk.ask(staff_client.fetch_model)
    if isinstance(model, Failed):
        if desk.session is None:
            st.rerun()
        st.error(desk.explain(model))
        return
    if model.source != "real":
        st.warning(text["model.invented"])
    st.write(text["model.offline"].format(rows=format_number(model.rows, desk.language)))
    _show_version(desk, model)
    _show_performance(desk, model)
    _show_reliability(desk, model)
    _show_fairness(desk, model.fairness)


def _show_version(desk: Desk, model: Model) -> None:
    text = desk.text
    st.subheader(text["model.version"])
    values = {
        "bundle": model.bundle_id,
        "policy": model.policy_version,
        "promoted": format_date(model.promoted_at, desk.language),
        "rationale": model.rationale,
        "warnings": model.warnings_accepted_because or NOTHING,
        "approve_below": format_percent(model.approve_below, desk.language, 1),
        "decline_from": format_percent(model.propose_decline_from, desk.language, 1),
    }
    rows = [
        {text["audit.what"]: text[f"model.{name}"], text["audit.value"]: _plain(value)}
        for name, value in values.items()
    ]
    st.table(rows, hide_index=True)


def _plain(written: str) -> str:
    """Keep what somebody typed from being read as Markdown in a table."""
    return "".join(f"\\{sign}" if sign in "\\`*_{}[]()#+!|<>$~:" else sign for sign in written)


def _show_performance(desk: Desk, model: Model) -> None:
    text = desk.text
    st.subheader(text["model.performance"])
    st.write(text["model.intervals"])
    rows = [
        {
            text["audit.what"]: text[f"model.measure.{name}"],
            text["audit.value"]: _write(model.performance[name], desk.language),
            text["model.gain"]: _write(gain, desk.language, sign=True)
            if (gain := model.gain_over_logistic_regression.get(name))
            else NOTHING,
        }
        for name in MEASURES
        if name in model.performance
    ]
    st.table(rows, hide_index=True)
    st.write(text["model.lanes"])
    lanes = [
        {
            text["audit.lane"]: text[f"queue.lane.{lane.lane}"],
            text["model.share"]: format_percent(lane.share, desk.language, 1),
            text["model.defaulted"]: _write_share(lane.default_rate, desk.language),
        }
        for lane in model.lanes
    ]
    st.table(lanes, hide_index=True)


def _show_reliability(desk: Desk, model: Model) -> None:
    text = desk.text
    st.subheader(text["model.reliability"])
    steps = model.reliability
    farthest = max(steps, key=lambda step: abs(step.predicted - step.observed.value))
    st.write(
        text["model.reliability_summary"].format(
            predicted=format_percent(farthest.predicted, desk.language, 1),
            observed=format_percent(farthest.observed.value, desk.language, 1),
        )
    )
    highest = max(max(step.predicted, step.observed.high) for step in steps)
    points: list[Spec] = [
        {
            "predicted": step.predicted,
            "observed": step.observed.value,
            "low": step.observed.low,
            "high": step.observed.high,
        }
        for step in steps
    ]
    x: Spec = {"field": "predicted", "type": "quantitative", "title": text["model.predicted"]}
    x |= {"axis": _axis(), "scale": {"domain": [0, highest]}}
    y: Spec = {"type": "quantitative", "title": text["model.observed"], "axis": _axis()}
    y |= {"scale": {"domain": [0, highest]}}
    line = [{"predicted": 0, "observed": 0}, {"predicted": highest, "observed": highest}]
    layers = [
        {
            "data": {"values": line},
            "mark": {"type": "line", "color": _GREY, "strokeDash": [4, 4], "strokeWidth": 1},
            "encoding": {"x": x, "y": y | {"field": "observed"}},
        },
        *_points(points, x, y, "observed"),
    ]
    _draw(layers, 320)
    with st.expander(text["model.numbers"]):
        rows = [
            {
                text["model.predicted"]: format_percent(step.predicted, desk.language, 1),
                text["model.observed"]: _write_share(step.observed, desk.language),
                text["model.customers"]: format_number(step.rows, desk.language),
            }
            for step in steps
        ]
        st.table(rows, hide_index=True)


def _show_fairness(desk: Desk, fairness: Fairness) -> None:
    text = desk.text
    st.subheader(text["model.fairness"])
    st.write(text["model.fairness_intro"])
    for result in ("failed", "warning", "not evaluated", "passed"):
        found = [check for check in fairness.checks if check.result == result]
        if found:
            st.write(f"**{text[f'model.result.{result}']}: {len(found)}**")
            st.table([_describe_check(desk, check) for check in found], hide_index=True)
    st.write(text["model.groups_help"])
    for comparison in fairness.measurement.comparisons:
        st.markdown(f"#### {text[f'model.attribute.{comparison.attribute}']}")
        _show_groups(desk, comparison)


def _describe_check(desk: Desk, check: FairnessCheck) -> dict[str, str]:
    text = desk.text
    groups = [text[f"groups.{name}"] for name in check.groups]
    value = NOTHING if check.value is None else _write(check.value, desk.language)
    return {
        text["model.check"]: text[f"model.checks.{check.check}"],
        text["model.group"]: text["model.against"].join(groups)
        or text[f"model.attribute.{check.attribute}"],
        text["audit.value"]: value,
        text["model.limit"]: format_decimal(check.limit, desk.language, 2),
    }


def _show_groups(desk: Desk, comparison: Comparison) -> None:
    text, language = desk.text, desk.language
    measured = [
        (text[f"groups.{group.name}"], group.metrics[PRIMARY])
        for group in comparison.groups
        if group.metrics
    ]
    if len(measured) > 1:
        ordered = sorted(measured, key=lambda entry: entry[1].value)
        (lowest, low), (highest, high) = ordered[0], ordered[-1]
        st.write(
            text["model.groups_summary"].format(
                lowest=lowest,
                low=format_percent(low.value, language, 1),
                highest=highest,
                high=format_percent(high.value, language, 1),
            )
        )
        points: list[Spec] = [
            {"group": name, "value": found.value, "low": found.low, "high": found.high}
            for name, found in measured
        ]
        x: Spec = {
            "type": "quantitative",
            "title": text[f"model.metric.{PRIMARY}"],
            "axis": _axis() | {"titleAnchor": "start", "titleFontSize": 10},
        }
        low_end = min(found.low for _, found in measured)
        high_end = max(found.high for _, found in measured)
        # Never narrower than this, so that a tiny difference does not look like a large one
        margin = max(0.0, (NARROWEST - (high_end - low_end)) / 2)
        x |= {"scale": {"domain": [max(0.0, low_end - margin), min(1.0, high_end + margin)]}}
        y: Spec = {"field": "group", "type": "nominal", "title": None, "sort": None}
        y |= {"axis": {"labelLimit": 200, "ticks": False, "domain": False}}
        _draw(_points(points, x, y, "value", horizontal=True), 40 * len(points) + 50)
    rows = []
    for group in comparison.groups:
        row = {
            text["model.group"]: text[f"groups.{group.name}"],
            text["model.customers"]: format_number(group.rows, language),
        }
        for name in SHARES:
            metrics = group.metrics
            row[text[f"model.metric.{name}"]] = (
                _write_share(metrics[name], language) if metrics else text["model.suppressed"]
            )
        rows.append(row)
    st.table(rows, hide_index=True)


# Numbers and charts


def _write(found: Interval, language: str, *, sign: bool = False) -> str:
    value, low, high = (format_decimal(n, language) for n in (found.value, found.low, found.high))
    plus = "+" if sign and found.value > 0 else ""
    to = "to" if language == "en" else "bis"
    return f"{plus}{value} ({low} {to} {high})"


def _write_share(found: Interval | None, language: str) -> str:
    if found is None:
        return NOTHING
    value, low, high = (
        format_percent(n, language, 1) for n in (found.value, found.low, found.high)
    )
    return f"{value} ({low} {'to' if language == 'en' else 'bis'} {high})"


def _axis() -> Spec:
    return {"format": ".0%", "gridColor": "#e6e6e6", "domain": False, "tickCount": 6}


def _points(
    points: list[Spec],
    x: Spec,
    y: Spec,
    value: str,
    *,
    horizontal: bool = False,
) -> list[Spec]:
    """Draw each value as a dot with a line for its interval."""
    along, end = (x, "x2") if horizontal else (y, "y2")
    tooltip = [{"field": name, "format": ".1%"} for name in (value, "low", "high")]
    span = {"x": x, "y": y, ("x" if horizontal else "y"): along | {"field": "low"}}
    dot = {"x": x, "y": y, ("x" if horizontal else "y"): along | {"field": value}}
    return [
        {
            "data": {"values": points},
            "mark": {"type": "rule", "color": _BLUE, "strokeWidth": 2, "opacity": 0.5},
            "encoding": {**span, end: {"field": "high"}, "tooltip": tooltip},
        },
        {
            "data": {"values": points},
            "mark": {"type": "point", "color": _BLUE, "filled": True, "size": 90, "opacity": 1},
            "encoding": {**dot, "tooltip": tooltip},
        },
    ]


def _draw(layers: list[Spec], height: int) -> None:
    config = {"view": {"stroke": None}, "axis": {"labelColor": "#404040", "titleColor": "#404040"}}
    spec = {"layer": layers, "height": height, "config": config}
    st.vega_lite_chart(spec, width="stretch", theme=None)
