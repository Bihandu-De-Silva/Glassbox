"""Figures about the human reviews: for auditors in total, for officers about themselves."""

import streamlit as st

from glassbox.ui import staff_client
from glassbox.ui.staff_client import Failed, Figures
from glassbox.ui.staff_state import Desk
from glassbox.ui.text import NOTHING, format_number, format_percent


def show_oversight(desk: Desk) -> None:
    text = desk.text
    st.header(text["oversight.heading"])
    found = desk.ask(staff_client.fetch_oversight)
    if isinstance(found, Failed):
        if desk.session is None:
            st.rerun()
        st.error(desk.explain(found))
        return
    st.write(text["oversight.intro"])
    st.write(text["oversight.definition"])
    st.caption(text["oversight.small"])
    for row in found.long_rows:
        count = format_number(row.confirmed, desk.language)
        st.warning(text["oversight.long_row"].format(name=row.officer, count=count))
    _show_table(desk, text["oversight.total"], {text["oversight.all"]: found.total})
    lanes = {text[f"queue.lane.{entry.lane}"]: entry.figures for entry in found.by_lane}
    _show_table(desk, text["oversight.by_lane"], lanes)
    months = {entry.month: entry.figures for entry in found.by_month}
    _show_table(desk, text["oversight.by_month"], months)
    if found.by_group is not None:
        groups = {text[f"groups.{entry.group}"]: entry.figures for entry in found.by_group}
        _show_table(desk, text["oversight.by_group"], groups, text["oversight.invented"])


def show_own_figures(desk: Desk) -> None:
    """Tell officers about themselves only. Nothing here keeps them from working."""
    text = desk.text
    found = desk.ask(staff_client.fetch_own_oversight)
    if isinstance(found, Failed):
        return  # The cases matter more, and their own message says what is wrong.
    if found.confirmed_in_a_row >= found.warn_after:
        count = format_number(found.confirmed_in_a_row, desk.language)
        st.info(text["oversight.own_row"].format(count=count))
    with st.expander(text["oversight.own"]):
        st.write(text["oversight.own_intro"])
        st.write(text["oversight.definition"])
        st.caption(text["oversight.small"])
        st.table([_describe(desk, found.figures)], hide_index=True)


def _show_table(desk: Desk, title: str, rows: dict[str, Figures], note: str = "") -> None:
    st.subheader(title)
    if note:
        st.warning(note)
    if not rows:
        st.write(desk.text["oversight.none"])
        return
    st.table(
        [{title: name} | _describe(desk, found) for name, found in rows.items()], hide_index=True
    )


def _describe(desk: Desk, found: Figures) -> dict[str, str]:
    text, language = desk.text, desk.language

    def share(value: float | None, basis: int) -> str:
        if value is not None:
            return format_percent(value, language, 1)
        return text["oversight.too_few"].format(count=basis) if basis else NOTHING

    seconds = share(None, found.cases)
    if found.median_seconds is not None:
        number = format_number(found.median_seconds, language)
        seconds = text["oversight.seconds"].format(seconds=number)
    return {
        text["oversight.cases"]: format_number(found.cases, language),
        text["oversight.overrides"]: share(found.override_rate, found.proposals),
        text["oversight.time"]: seconds,
        text["oversight.agreement"]: share(found.agreement, found.first_views),
    }
