"""What officers and auditors both see of a case."""

import streamlit as st

from glassbox.ui.client import History
from glassbox.ui.layout import describe_changes, show_history
from glassbox.ui.staff_client import Application, Assessment
from glassbox.ui.staff_state import Desk
from glassbox.ui.text import format_number


def show_facts(desk: Desk, application: Application | None, history: History | None) -> None:
    text = desk.text
    if application is None or history is None:
        st.warning(text["case.erased"])
        return
    limit = format_number(application.requested_limit, desk.language)
    st.write(f"{text['case.requested_limit']} **{limit}**")
    show_history(history, desk.language, text)


def show_details(desk: Desk, assessment: Assessment) -> None:
    text = desk.text
    if assessment.reasons:
        st.write(text["assessment.reasons"])
        st.markdown("\n".join(f"- {reason.text}" for reason in assessment.reasons))
    else:
        st.write(text["reasons.none"])
    if assessment.alternatives:
        st.write(text["assessment.alternatives"])
        lines = [
            f"- {describe_changes(change.changes, desk.language, text)}"
            for change in assessment.alternatives
        ]
        st.markdown("\n".join(lines))
    else:
        st.write(text.get(f"assessment.{assessment.search}", text["assessment.search_failed"]))
    with st.expander(text["assessment.contributions"]):
        st.write(text["assessment.contributions_help"])
        rows = [
            {
                text["assessment.feature"]: text[f"features.{part.feature}"],
                text["assessment.effect"]: text[f"assessment.{_direction(part.log_odds)}"],
                text["assessment.size"]: _write_effect(part.log_odds, desk.language),
            }
            for part in assessment.contributions
        ]
        st.table(rows, hide_index=True)


def _direction(log_odds: float) -> str:
    if round(log_odds, 2) == 0:
        return "no_effect"
    return "raises" if log_odds > 0 else "lowers"


def _write_effect(log_odds: float, language: str) -> str:
    written = f"{log_odds:+.2f}"
    return written if language == "en" else written.replace(".", ",")
