"""The page where an applicant applies and sees the status.

Streamlit calls `show_page` again after every action of the reader. What must survive that is in
`st.session_state`.
"""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import streamlit as st

from glassbox.ui import client
from glassbox.ui.settings import UiSettings
from glassbox.ui.state import Attempt, new_attempt
from glassbox.ui.text import LANGUAGES, load_text, parse_number, rewrite_number

CONTRACT_TYPES = ("cash", "revolving")
NUMBERS = ("requested_amount", "goods_price", "annuity", "income", "years_employed")
TABS = ("apply.tab", "status.tab")
CREDENTIALS = ("reference", "access_code")

# Streamlit's own hints in a field, such as "Press Enter to apply", exist in English only.
# Its grey for captions has too little contrast.
_STYLE = """<style>
[data-testid="InputInstructions"] {display: none}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * {
  color: #595959; opacity: 1
}
</style>"""


def show_page() -> None:
    settings = UiSettings()
    state = st.session_state
    language, text = _choose_language()
    st.set_page_config(page_title=text["page.title"], page_icon=":material/balance:")
    st.html(_STYLE)
    # Screen readers need the language. It is one of LANGUAGES, never text from outside.
    st.html(
        f"<script>document.documentElement.lang = '{language}'</script>",
        unsafe_allow_javascript=True,
    )
    if settings.env == "demo":
        st.warning(text["page.demo_banner"], icon=":material/science:")
    st.title(text["page.title"])
    st.write(text["page.intro"])

    apply, status = st.tabs([text[name] for name in TABS], key="tab", on_change="rerun")
    with apply:
        if "receipt" in state:
            _show_receipt(state.receipt, text)
        else:
            _show_form(text, str(settings.api_url))
    with status:
        _show_status(text, str(settings.api_url))


def _choose_language() -> tuple[str, dict[str, str]]:
    state = st.session_state
    browser = (st.context.locale or "").lower()
    preferred = "de" if browser.startswith("de") else "en"
    texts = {code: load_text(code) for code in LANGUAGES}
    language = st.segmented_control(
        texts["en"]["page.language"],
        LANGUAGES,
        default=preferred,
        required=True,
        format_func=lambda code: texts[code]["page.language_name"],
        key="language",
        bind="query-params",
    )
    language = language or preferred
    if state.get("shown_language", language) != language:
        _translate_form(state.shown_language, language)
        for name in TABS:  # Stay on the same tab, although its name changes.
            if state.get("tab") == texts[state.shown_language][name]:
                state.tab = texts[language][name]
    state.shown_language = language
    return language, texts[language]


def _translate_form(old: str, new: str) -> None:
    """Keep what is already filled in: 12,000 becomes 12.000, and the chosen option stays."""
    state = st.session_state
    for name in NUMBERS:
        if name in state:
            state[name] = rewrite_number(state[name], old, new)
    if "contract_type" in state:
        # The browser sends the label of the option. Setting the value makes it send the new one.
        state.contract_type = state.contract_type


def _show_form(text: dict[str, str], api_url: str) -> None:
    state = st.session_state
    attempt: Attempt | None = state.get("attempt")
    problems: Mapping[str, str] = state.get("form_problems", {})
    st.header(text["apply.heading"])
    if attempt and attempt.unsure:
        # The same application must be sent again, so there is nothing to change meanwhile.
        st.warning(text["apply.unsure"])
    else:
        _show_fields(problems, text)
    if problems:
        wrong = [name for name in ("contract_type", *NUMBERS) if name in problems]
        st.error("\n- ".join([text["apply.refused"], *(text[f"fields.{n}.label"] for n in wrong)]))
    if state.get("not_saved"):
        st.error(text["apply.not_saved"])
    st.button(
        text["apply.retry" if attempt and attempt.unsure else "apply.submit"],
        type="primary",
        key="submit",
        on_click=_start_sending,
        disabled=attempt is not None and attempt.sending,
    )
    if attempt and attempt.sending:
        with st.spinner(text["apply.sending"]), client.connect(api_url) as http:
            outcome = client.submit(http, attempt.application, attempt.key)
        _finish_sending(attempt, outcome)
        st.rerun()


def _show_fields(problems: Mapping[str, str], text: dict[str, str]) -> None:
    # Not disabled while sending: Streamlit empties a disabled field.
    st.write(text["apply.intro"])
    st.radio(
        text["fields.contract_type.label"],
        CONTRACT_TYPES,
        index=None,
        format_func=lambda name: text[f"fields.contract_type.{name}"],
        captions=[text[f"fields.contract_type.{name}_hint"] for name in CONTRACT_TYPES],
        key="contract_type",
        persist_state="page",
    )
    _show_problem("contract_type", problems, text)
    for name in NUMBERS:
        _show_input(name, problems, text, max_chars=20)


def _start_sending() -> None:
    state = st.session_state
    attempt: Attempt | None = state.get("attempt")
    if attempt is None:
        state.attempt = new_attempt(_read_form())
    elif not attempt.sending:
        state.attempt = replace(attempt, sending=True)
    state.pop("form_problems", None)
    state.pop("not_saved", None)


def _read_form() -> dict[str, Any]:
    """Leave out what is empty. The service decides what is required and what is wrong."""
    state = st.session_state
    application: dict[str, Any] = {}
    if state.contract_type is not None:
        application["contract_type"] = state.contract_type
    for name in NUMBERS:
        if state[name].strip():
            application[name] = parse_number(state[name], state.shown_language)
    return application


def _finish_sending(
    attempt: Attempt, outcome: client.Receipt | client.Refused | client.NotSaved | client.Unsure
) -> None:
    state = st.session_state
    state.attempt = attempt.after(outcome)
    if state.attempt is not None:
        return
    match outcome:
        case client.Receipt():
            state.receipt = outcome
        case client.Refused(fields):
            state.form_problems = fields
        case client.NotSaved():
            state.not_saved = True


def _show_receipt(receipt: client.Receipt, text: dict[str, str]) -> None:
    state = st.session_state
    for name in ("contract_type", *NUMBERS):
        state.pop(name, None)  # The answers are stored, so the page forgets them.
    st.header(text["receipt.heading"])
    _show_outcome(receipt.status, text)
    st.write(text["receipt.reference"])
    st.code(receipt.reference, language=None)
    if state.get("code_kept"):
        st.write(text["receipt.come_back"])
        st.button(text["receipt.new"], key="new", on_click=_forget_receipt)
        return
    st.write(text["receipt.access_code"])
    st.code(receipt.access_code, language=None, wrap_lines=True)
    st.warning(text["receipt.keep"])
    st.button(text["receipt.kept"], type="primary", key="kept", on_click=_hide_code)


def _hide_code() -> None:
    state = st.session_state
    state.receipt = state.receipt.model_copy(update={"access_code": ""})
    state.code_kept = True


def _forget_receipt() -> None:
    for name in ("receipt", "code_kept"):
        st.session_state.pop(name, None)


def _show_status(text: dict[str, str], api_url: str) -> None:
    state = st.session_state
    outcome = state.get("status_outcome")
    problems = outcome.fields if isinstance(outcome, client.Refused) else {}
    st.header(text["status.heading"])
    st.write(text["status.intro"])
    for name in CREDENTIALS:
        _show_input(name, problems, text, max_chars=64)
    st.button(text["status.show"], type="primary", key="show_status", on_click=_start_status)

    credentials = state.get("status_request")
    if credentials is not None:  # An empty one is sent too, and the service names what is missing.
        with st.spinner(text["status.loading"]), client.connect(api_url) as http:
            state.status_outcome = client.fetch_status(http, credentials)
        del state.status_request
        st.rerun()
    match outcome:
        case client.StatusView():
            _show_outcome(outcome.status, text)
            st.write(f"{text['receipt.reference']} {outcome.reference}")
        case client.SignInFailed():
            st.error(text["status.sign_in_failed"])
        case client.Unavailable():
            st.error(text["status.unavailable"])


def _start_status() -> None:
    state = st.session_state
    # Both are printed in capitals and without spaces, but people type and copy them differently.
    written = {name: "".join(state[name].split()).upper() for name in CREDENTIALS}
    state.status_request = {name: value for name, value in written.items() if value}
    state.pop("status_outcome", None)


def _show_outcome(status: str, text: dict[str, str]) -> None:
    show = st.success if status == "approved" else st.info
    show(text[f"outcome.{status}.detail"], title=text[f"outcome.{status}.title"])


def _show_input(
    name: str,
    problems: Mapping[str, str],
    text: dict[str, str],
    *,
    max_chars: int,
) -> None:
    with st.container(gap="xsmall"):
        st.text_input(
            text[f"fields.{name}.label"],
            key=name,
            max_chars=max_chars,
            autocomplete="off",
            persist_state="page",
        )
        st.caption(text[f"fields.{name}.hint"])
        _show_problem(name, problems, text)


def _show_problem(name: str, problems: Mapping[str, str], text: dict[str, str]) -> None:
    if name in problems:
        message = text.get(f"problems.{problems[name]}", text["problems.other"])
        st.markdown(f":red[:material/error: {message}]")
