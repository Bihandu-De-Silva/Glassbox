"""The queue and the case screen: first the facts, then a view, then what the model says.

Nothing is preselected, and approving takes as many steps as declining.
"""

from datetime import UTC, datetime, timedelta
from functools import partial

import streamlit as st

from glassbox.ui import staff_client
from glassbox.ui.layout import describe_changes, show_history
from glassbox.ui.staff_client import Assessment, Case, Failed, Result, WaitingCase
from glassbox.ui.staff_state import Desk
from glassbox.ui.text import format_number

VERDICTS = ("approve", "decline")
CATEGORIES = (
    "repayment_history",
    "credit_use",
    "payment_amount",
    "requested_limit",
    "unclear_data",
    "other_circumstances",
)
FILTERS = {
    "stage": ("first", "contest"),
    "lane": ("borderline", "decline_proposed"),
    "flag": ("large_raise", "data_quality", "out_of_distribution"),
}
SHOWN = 20  # The oldest cases come first, so there is no need to scroll through all.


def show_reviews(desk: Desk) -> None:
    state = st.session_state
    if notice := state.pop("staff_notice", None):
        st.success(desk.text[notice])
    if problem := state.pop("staff_problem", None):
        st.error(desk.explain(problem))
        if problem.result:
            _show_result(desk, problem.result)
    case: Case | None = state.get("staff_case")
    if case is None:
        _show_queue(desk)
        return
    if state.staff_case_language != desk.language:
        case = _translate(desk, case)
    _show_case(desk, case)


# The queue


def _show_queue(desk: Desk) -> None:
    text = desk.text
    st.header(text["queue.heading"])
    chosen = {}
    for column, (name, values) in zip(st.columns(len(FILTERS)), FILTERS.items(), strict=True):
        value = column.selectbox(
            text[f"queue.filters.{name}"],
            values,
            index=None,
            placeholder=text["queue.filters.all"],
            format_func=partial(_name_filter, desk, name),
            key=f"staff_filter_{name}",
            persist_state="page",
        )
        if value is not None:
            chosen[name] = value
    cases = desk.ask(lambda http, session: staff_client.fetch_queue(http, session, chosen))
    st.button(text["queue.refresh"], key="refresh")  # Every click runs the page again.
    if isinstance(cases, Failed):
        if desk.session is None:
            st.rerun()
        st.error(desk.explain(cases))
        return
    if not cases:
        st.info(text["queue.none_found" if chosen else "queue.empty"])
        return
    st.write(text["queue.count"].format(count=len(cases)))
    for case in cases[:SHOWN]:
        _show_line(desk, case)
    if len(cases) > SHOWN:
        st.caption(text["queue.more"].format(count=len(cases) - SHOWN))


def _name_filter(desk: Desk, name: str, value: str) -> str:
    return desk.text[f"queue.{name}.{value}"]


def _show_line(desk: Desk, case: WaitingCase) -> None:
    text = desk.text
    with st.container(border=True, horizontal=True, vertical_alignment="center"):
        with st.container(gap="xxsmall"):
            st.markdown(f"**{_describe_lane(desk, case)}**")
            waited = _write_duration(desk, datetime.now(UTC) - case.waiting_since)
            notes = [text["queue.waiting"].format(time=waited)]
            notes += [text[f"queue.flag.{flag}"] for flag in case.flags]
            st.caption(" · ".join(notes))
        st.button(
            text["queue.open"].format(reference=case.reference),
            key=f"open_{case.decision_id}",
            on_click=_open,
            args=[desk, case],
        )


def _describe_lane(desk: Desk, case: WaitingCase | Case) -> str:
    lane = desk.text[f"queue.lane.{case.lane}"]
    return f"{desk.text['queue.stage.contest']} · {lane}" if case.stage == "contest" else lane


def _write_duration(desk: Desk, waited: timedelta) -> str:
    minutes = max(0, int(waited.total_seconds() // 60))
    for unit, size in (("days", 1_440), ("hours", 60)):
        if minutes >= size:
            return desk.text[f"queue.time.{unit}"].format(count=minutes // size)
    return desk.text["queue.time.minutes"].format(count=minutes)


def _open(desk: Desk, waiting: WaitingCase) -> None:
    _keep(
        desk,
        desk.ask(
            lambda http, session: staff_client.open_case(
                http, session, waiting.decision_id, desk.language
            )
        ),
    )


def _keep(desk: Desk, answer: Case | Failed) -> None:
    """Show this case from now on, or say why that did not work."""
    state = st.session_state
    if isinstance(answer, Failed):
        if desk.session is not None:
            state.staff_problem = answer
            if answer.result:  # There is nothing left to do here.
                state.pop("staff_case", None)
        return
    state.staff_case = answer
    state.staff_case_language = desk.language


def _translate(desk: Desk, case: Case) -> Case:
    """Get the reasons in the new language. The time since the case was opened goes on."""
    answer = desk.ask(
        lambda http, session: staff_client.open_case(http, session, case.decision_id, desk.language)
    )
    if isinstance(answer, Failed):
        return case
    translated = answer.model_copy(update={"opened": case.opened})
    _keep(desk, translated)
    return translated


# One case


def _show_case(desk: Desk, case: Case) -> None:
    text = desk.text
    st.button(text["case.back"], key="back", on_click=_leave)
    st.header(case.reference)
    st.write(_describe_lane(desk, case))
    for flag in case.flags:
        st.warning(text[f"case.flag.{flag}"])

    st.subheader(text["case.facts"])
    if case.application is None or case.history is None:
        st.warning(text["case.erased"])
    else:
        limit = format_number(case.application.requested_limit, desk.language)
        st.write(f"{text['case.requested_limit']} **{limit}**")
        show_history(case.history, desk.language, text)
    if case.statement is not None:
        st.subheader(text["case.statement"])
        if case.statement:
            st.text(case.statement)  # Never as Markdown or HTML: an applicant wrote it.
        else:
            st.write(text["case.no_statement"])

    if case.preliminary_needed:
        _show_preliminary(desk, case)
        return
    _show_assessment(desk, case)
    if case.results:
        st.subheader(text["case.earlier"])
        for result in case.results:
            _show_result(desk, result)
    _show_decision(desk, case)


def _show_preliminary(desk: Desk, case: Case) -> None:
    text = desk.text
    st.subheader(text["preliminary.heading"])
    st.write(text["preliminary.intro"])
    st.radio(
        text["preliminary.question"],
        VERDICTS,
        index=None,
        format_func=lambda verdict: text[f"verdict.{verdict}"],
        horizontal=True,
        key="staff_view",
    )
    if st.session_state.pop("staff_view_missing", False):
        st.error(text["preliminary.missing"])
    st.button(
        text["preliminary.send"],
        type="primary",
        key="send_view",
        on_click=_send_view,
        args=[desk, case],
    )


def _send_view(desk: Desk, case: Case) -> None:
    verdict = st.session_state.get("staff_view")
    if verdict is None:
        st.session_state.staff_view_missing = True
        return
    _keep(
        desk,
        desk.ask(
            lambda http, session: staff_client.send_view(
                http, session, case, verdict, desk.language
            )
        ),
    )


def _show_assessment(desk: Desk, case: Case) -> None:
    text = desk.text
    st.subheader(text["assessment.heading"])
    if case.preliminary is not None:
        view = text[f"verdict.{case.preliminary}"]
        st.write(text["assessment.your_view"].format(view=view))
    if case.probability is not None:
        risk = (
            f"{case.probability:.0%}"
            if desk.language == "en"
            else f"{case.probability * 100:.0f} %"
        )
        st.write(text["assessment.risk"].format(risk=risk))
    st.write(text[f"assessment.lane.{case.lane}"])
    st.caption(text["assessment.limits"])
    if case.assessment is None:
        st.warning(text["assessment.unavailable"])
        return
    if case.assessment.latest_status_decides:
        st.warning(text["assessment.latest_status_decides"])
    _show_details(desk, case.assessment)


def _show_details(desk: Desk, assessment: Assessment) -> None:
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


def _show_decision(desk: Desk, case: Case) -> None:
    text, state = desk.text, st.session_state
    st.subheader(text["case.decision"])
    st.radio(
        text["case.verdict"],
        VERDICTS,
        index=None,
        format_func=lambda verdict: text[f"verdict.{verdict}"],
        horizontal=True,
        key="staff_verdict",
    )
    st.selectbox(
        text["case.category"],
        CATEGORIES,
        index=None,
        placeholder=text["case.choose"],
        format_func=lambda category: text[f"category.{category}"],
        key="staff_category",
    )
    st.caption(text["case.category_hint"])
    st.text_area(text["case.rationale"], key="staff_rationale", max_chars=2_000)
    st.caption(text["case.rationale_hint"])
    if state.pop("staff_incomplete", False):
        st.error(text["case.incomplete"])
    st.button(text["case.save"], type="primary", key="decide", on_click=_decide, args=[desk, case])


def _decide(desk: Desk, case: Case) -> None:
    state = st.session_state
    decision = {
        "verdict": state.staff_verdict,
        "category": state.staff_category,
        "rationale": state.staff_rationale.strip(),
    }
    answer = desk.ask(
        lambda http, session: staff_client.send_decision(http, session, case, decision)
    )
    if isinstance(answer, Failed):
        if answer.code == "invalid_request":
            state.staff_incomplete = True
        elif desk.session is not None:
            state.staff_problem = answer
            if answer.result:
                _leave()
        return
    state.staff_notice = f"case.saved.{answer.verdict}"
    _leave()


def _leave() -> None:
    """Go back to the queue, and take nothing along to the next case."""
    for name in ("case", "case_language", "view", "verdict", "category", "rationale"):
        st.session_state.pop(f"staff_{name}", None)


def _show_result(desk: Desk, result: Result) -> None:
    text = desk.text
    with st.container(border=True):
        st.write(
            text[f"result.{result.verdict}"].format(
                name=result.decided_by, time=desk.write_time(result.decided_at)
            )
        )
        st.write(f"{text['result.category']} {text[f'category.{result.category}']}")
        st.text(result.rationale)
