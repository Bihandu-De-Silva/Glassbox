"""The pages for auditors: one decision, the audit log and the active model. Nothing can be edited.

Computing a decision again changes nothing about it. It only adds an entry to the audit log.
"""

from collections.abc import Callable, Mapping

import streamlit as st

from glassbox.ui import staff_client
from glassbox.ui.staff_client import Action, DecisionLine, Event, Failed, Record, Replay
from glassbox.ui.staff_model import show_model
from glassbox.ui.staff_oversight import show_oversight
from glassbox.ui.staff_parts import show_details, show_facts
from glassbox.ui.staff_state import Desk
from glassbox.ui.text import NOTHING, format_number, format_percent

SHOWN = 10


def show_audit(desk: Desk) -> None:
    sections: Mapping[str, Callable[[Desk], None]] = {
        "decisions": _show_decisions,
        "log": _show_log,
        "model": show_model,
        "oversight": show_oversight,
    }
    chosen = st.segmented_control(
        desk.text["audit.sections"],
        list(sections),
        default="decisions",
        required=True,
        format_func=lambda name: desk.text[f"audit.section.{name}"],
        key="staff_section",
    )
    sections[chosen or "decisions"](desk)


# Decisions


def _show_decisions(desk: Desk) -> None:
    state = st.session_state
    if problem := state.pop("staff_problem", None):
        st.error(desk.explain(problem))
    record: Record | None = state.get("staff_record")
    if record is None:
        _show_search(desk)
        return
    if state.staff_record_language != desk.language:
        _open(desk, record)
        record = state.staff_record
    _show_record(desk, record)


def _show_search(desk: Desk) -> None:
    text = desk.text
    st.header(text["audit.decisions"])
    st.text_input(
        text["audit.reference"], key="staff_reference", max_chars=64, persist_state="page"
    )
    st.caption(text["audit.reference_hint"])
    wanted = "".join(st.session_state.staff_reference.split()).upper()
    found = desk.ask(lambda http, session: staff_client.find_decisions(http, session, wanted))
    if isinstance(found, Failed):
        if desk.session is None:
            st.rerun()
        st.error(desk.explain(found))
        return
    if not found:
        st.info(text["audit.not_found" if wanted else "audit.none_yet"])
        return
    if not wanted:
        st.write(text["audit.latest"])
    for line in found[:SHOWN]:
        with st.container(border=True, horizontal=True, vertical_alignment="center"):
            with st.container(gap="xxsmall"):
                st.markdown(f"**{text[f'audit.state.{line.state}']}**")
                st.caption(
                    f"{desk.write_time(line.created_at)} · {text[f'queue.lane.{line.lane}']}"
                )
            st.button(
                text["queue.open"].format(reference=line.reference),
                key=f"open_{line.decision_id}",
                on_click=_open,
                args=[desk, line],
            )


def _open(desk: Desk, line: DecisionLine | Record) -> None:
    state = st.session_state
    answer = desk.ask(
        lambda http, session: staff_client.fetch_record(
            http, session, line.decision_id, desk.language
        )
    )
    if isinstance(answer, Failed):
        if desk.session is not None:
            state.staff_problem = answer
        return
    state.staff_record = answer
    state.staff_record_language = desk.language


def _close() -> None:
    for name in ("staff_record", "staff_record_language", "staff_replay"):
        st.session_state.pop(name, None)


def _show_record(desk: Desk, record: Record) -> None:
    text = desk.text
    st.button(text["audit.back"], key="back", on_click=_close)
    st.header(record.reference)
    st.write(f"**{text[f'audit.state.{record.state}']}**")

    st.subheader(text["audit.replay"])
    st.write(text["audit.replay_help"])
    st.button(
        text["audit.replay_now"],
        key="replay",
        type="primary",
        on_click=_replay,
        args=[desk, record],
    )
    if result := st.session_state.get("staff_replay"):
        _show_replay(desk, result)

    st.subheader(text["audit.timeline"])
    _show_timeline(desk, record)

    st.subheader(text["audit.system"])
    st.table(
        [
            {text["audit.what"]: text[f"audit.{name}"], text["audit.value"]: value}
            for name, value in {
                "risk": format_percent(record.probability, desk.language, 2),
                "lane": text[f"queue.lane.{record.lane}"],
                "notes": ", ".join(text[f"queue.flag.{flag}"] for flag in record.flags) or NOTHING,
                "bundle": record.bundle_id,
                "policy": record.policy_version,
                "id": str(record.decision_id),
            }.items()
        ],
        hide_index=True,
    )
    if record.explanation is None:
        st.warning(text["assessment.unavailable"])
    else:
        show_details(desk, record.explanation)
    st.subheader(text["case.facts"])
    show_facts(desk, record.application, record.history)


def _show_timeline(desk: Desk, record: Record) -> None:
    """List the entries of the audit log, each with what is stored about it."""
    text = desk.text
    actions = {kind: [a for a in record.actions if a.kind == kind] for kind in _KINDS.values()}
    for event in record.events:
        with st.container(border=True, gap="xxsmall"):
            title = text.get(f"audit.event.{event.type}", event.type)
            st.markdown(f"**{title}**")
            number = format_number(event.sequence, desk.language)
            entry = text["audit.entry"].format(number=number)
            st.caption(f"{desk.write_time(event.occurred_at)} · {entry}")
            _show_event(desk, event, actions, record)


# The events about what an officer did, and how the record calls it
_KINDS = {"review_preliminary": "preliminary", "review_decision": "decision"}


def _show_event(
    desk: Desk, event: Event, actions: Mapping[str, list[Action]], record: Record
) -> None:
    text = desk.text
    kind = _KINDS.get(event.type)
    if kind and actions[kind]:
        action = actions[kind].pop(0)
        verdict = text[f"verdict.{action.verdict}"]
        st.write(text["audit.action"].format(name=action.officer, verdict=verdict))
        if action.category:
            st.write(f"{text['result.category']} {text[f'category.{action.category}']}")
        if action.rationale:
            st.text(action.rationale)
        seconds = format_number(action.seconds, desk.language)
        st.caption(text["audit.seconds"].format(seconds=seconds))
    elif event.type == "contest_recorded" and record.contest is not None:
        if record.contest.statement:
            st.text(record.contest.statement)  # Never as Markdown or HTML
        else:
            st.write(text["case.no_statement"])


def _replay(desk: Desk, record: Record) -> None:
    state = st.session_state
    answer = desk.ask(lambda http, session: staff_client.replay(http, session, record.decision_id))
    if isinstance(answer, Failed):
        if desk.session is not None:
            state.staff_problem = answer
        return
    _open(desk, record)  # The replay is a new entry in the log.
    state.staff_replay = answer


def _show_replay(desk: Desk, result: Replay) -> None:
    text = desk.text
    match result.outcome:
        case "match":
            st.success(text["audit.match"])
        case "mismatch":
            st.error(text["audit.mismatch"])
            st.table(
                [
                    {
                        text["audit.what"]: text.get(
                            f"audit.aspect.{difference.aspect}", difference.aspect
                        ),
                        text["audit.recorded"]: _or_dash(difference.recorded),
                        text["audit.computed"]: _or_dash(difference.computed),
                    }
                    for difference in result.differences
                ],
                hide_index=True,
            )
        case _:
            reason = text.get(f"audit.obstacle.{result.obstacle}", "")
            st.warning(f"{text['audit.not_possible']} {reason}")


def _or_dash(value: str | None) -> str:
    return value or NOTHING


# The audit log


def _show_log(desk: Desk) -> None:
    text = desk.text
    st.header(text["log.heading"])
    st.write(text["log.intro"])
    st.button(text["log.check"], key="check_log", type="primary", on_click=_check, args=[desk])
    result = st.session_state.pop("staff_check", None)
    if result is None:
        return
    if isinstance(result, Failed):
        st.error(desk.explain(result))
        return
    checked = format_number(result.checked, desk.language)
    if result.broken is None:
        st.success(text["log.passed"].format(count=checked))
        if result.last_hash:
            st.write(text["log.anchor"])
            st.code(f"{result.checked}:{result.last_hash}", language=None, wrap_lines=True)
        return
    number = format_number(result.broken.sequence, desk.language)
    st.error(text["log.broken"].format(number=number, count=checked))
    st.text(result.broken.reason)
    st.write(text["log.what_now"])


def _check(desk: Desk) -> None:
    answer = desk.ask(staff_client.check_log)
    if desk.session is not None:
        st.session_state.staff_check = answer
