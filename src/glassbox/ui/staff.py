"""The entrance for the staff. What somebody sees next depends on their role.

The service checks the role at every request. Choosing the pages here is only a convenience.
"""

from collections.abc import Callable, Mapping

import streamlit as st

from glassbox.ui import client, staff_client
from glassbox.ui.layout import begin_page, choose_language, load_texts
from glassbox.ui.settings import UiSettings
from glassbox.ui.staff_audit import show_audit
from glassbox.ui.staff_reviews import show_reviews
from glassbox.ui.staff_state import Desk

Page = Callable[[Desk], None]

_PAGES: Mapping[str, Page] = {"officer": show_reviews, "auditor": show_audit}


def show_staff_page() -> None:
    settings = UiSettings()
    texts = load_texts("", "staff")
    language = choose_language(texts)
    text = texts[language]
    begin_page(text["staff.title"], language, text, settings)
    desk = Desk(language, text, str(settings.api_url))
    if desk.session is None:
        _show_sign_in(desk)
        return
    with st.container(horizontal=True, vertical_alignment="center"):
        role = text[f"staff.roles.{desk.session.role}"]
        st.write(text["staff.signed_in"].format(name=desk.session.username, role=role))
        st.button(text["staff.sign_out"], key="sign_out", on_click=desk.sign_out)
    _show_emergency_stop(desk)
    page = _PAGES.get(desk.session.role)
    if page is None:
        st.info(text["staff.no_pages"])
        return
    page(desk)


def _show_emergency_stop(desk: Desk) -> None:
    found = desk.ask(staff_client.fetch_auto_approval)
    if isinstance(found, staff_client.Failed):
        if desk.session is None:
            st.rerun()
        return  # The page below asks the same service, and says what is wrong.
    if not found.paused:
        return
    if found.since is None or found.reason is None:
        st.warning(desk.text["staff.stop.unknown"])
        return
    since = desk.write_time(found.since)
    st.warning(desk.text["staff.stop.paused"].format(since=since))
    st.text(desk.text["staff.stop.reason"].format(reason=found.reason))


def _show_sign_in(desk: Desk) -> None:
    text = desk.text
    st.header(text["staff.sign_in"])
    if notice := st.session_state.pop("sign_in_problem", None):
        st.error(text.get(f"staff.problems.{notice}", text["staff.problems.unavailable"]))
    with st.form("staff_sign_in", border=False):  # So that Enter works
        st.text_input(text["staff.username"], key="username", max_chars=64, autocomplete="username")
        st.text_input(
            text["staff.password"],
            key="password",
            type="password",
            max_chars=256,
            autocomplete="current-password",
        )
        st.form_submit_button(
            text["staff.sign_in"], type="primary", key="sign_in", on_click=_sign_in, args=[desk]
        )
    st.caption(text["staff.for_staff_only"])


def _sign_in(desk: Desk) -> None:
    state = st.session_state
    with client.connect(desk.api_url) as http:
        answer = staff_client.sign_in(http, state.username.strip(), state.password)
    if isinstance(answer, staff_client.Failed):
        state.sign_in_problem = answer.code
        return
    state.staff = answer
