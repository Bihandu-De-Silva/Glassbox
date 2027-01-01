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
from glassbox.ui.text import (
    LANGUAGES,
    format_date,
    format_number,
    load_text,
    parse_number,
    rewrite_number,
)

NUMBERS = ("requested_limit",)
FIELDS = ("account_id", *NUMBERS)
TABS = ("apply.tab", "decision.tab")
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

    apply, decision = st.tabs([text[name] for name in TABS], key="tab", on_change="rerun")
    with apply:
        if "receipt" in state:
            _show_receipt(state.receipt, text)
        else:
            _show_form(language, text, str(settings.api_url))
    with decision:
        _show_decision(language, text, str(settings.api_url))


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
    """Keep what is already filled in: 12,000 becomes 12.000."""
    state = st.session_state
    for name in NUMBERS:
        if name in state:
            state[name] = rewrite_number(state[name], old, new)


def _show_form(language: str, text: dict[str, str], api_url: str) -> None:
    state = st.session_state
    attempt: Attempt | None = state.get("attempt")
    problems: Mapping[str, str] = state.get("form_problems", {})
    st.header(text["apply.heading"])
    if "accounts" not in state:
        with st.spinner(text["apply.loading"]), client.connect(api_url) as http:
            accounts = client.fetch_accounts(http)
        if isinstance(accounts, client.Unavailable):
            st.error(text["apply.unavailable"])
            st.button(text["apply.reload"], key="reload")  # Every click runs the page again.
            return
        state.accounts = {account.account_id: account.history for account in accounts}
    if attempt and attempt.unsure:
        # The same application must be sent again, so there is nothing to change meanwhile.
        st.warning(text["apply.unsure"])
    else:
        _show_fields(problems, language, text)
    if problems:
        wrong = [name for name in FIELDS if name in problems]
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


def _show_fields(problems: Mapping[str, str], language: str, text: dict[str, str]) -> None:
    # Not disabled while sending: Streamlit empties a disabled field.
    accounts: Mapping[str, client.History] = st.session_state.accounts
    st.write(text["apply.intro"])
    with st.container(gap="xsmall"):
        chosen = st.selectbox(
            text["fields.account_id.label"],
            list(accounts),
            index=None,
            format_func=lambda name: text.get(f"accounts.{name}", name),
            placeholder=text["fields.account_id.placeholder"],
            key="account_id",
            persist_state="page",
        )
        st.caption(text["fields.account_id.hint"])
        _show_problem("account_id", problems, text)
    if chosen is not None:
        _show_history(accounts[chosen], language, text)
    for name in NUMBERS:
        _show_input(name, problems, text, max_chars=20)


def _show_history(history: client.History, language: str, text: dict[str, str]) -> None:
    limit = format_number(history.current_limit, language)
    st.write(f"{text['history.current_limit']} **{limit}**")
    rows = [
        {
            text["history.month"]: text[f"history.months.{position}"],
            text["history.bill"]: format_number(month.bill, language),
            text["history.payment"]: format_number(month.payment, language),
            text["history.months_late"]: format_number(month.months_late, language),
        }
        for position, month in enumerate(history.months)
    ]
    st.table(rows, hide_index=True)
    st.caption(text["history.simulated"])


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
    if state.account_id is not None:
        application["account_id"] = state.account_id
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
    for name in FIELDS:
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


def _show_decision(language: str, text: dict[str, str], api_url: str) -> None:
    state = st.session_state
    outcome = state.get("decision")
    problems = outcome.fields if isinstance(outcome, client.Refused) else {}
    st.header(text["decision.heading"])
    st.write(text["decision.intro"])
    for name in CREDENTIALS:
        _show_input(name, problems, text, max_chars=64)
    st.button(text["decision.show"], type="primary", key="show_decision", on_click=_start_sign_in)

    credentials = state.get("sign_in")
    if credentials is not None:  # An empty one is sent too, and the service names what is missing.
        with st.spinner(text["decision.loading"]), client.connect(api_url) as http:
            state.decision = client.fetch_decision(http, credentials, LANGUAGES)
        # Asking for a second look needs them again. The fields may have changed until then.
        state.opened_with = state.pop("sign_in")
        st.rerun()
    if "contesting" in state:
        with st.spinner(text["contest.sending"]), client.connect(api_url) as http:
            sent = client.contest(http, state.opened_with, state.pop("contesting"))
            if sent:
                state.sign_in = state.opened_with  # Read the new status.
            state.contest_failed = not sent
        st.rerun()
    match outcome:
        case client.DecisionView():
            _show_outcome(outcome.status, text)
            st.write(f"{text['receipt.reference']} {outcome.reference}")
            if outcome.status == "not_approved":
                _show_explanation(outcome.explanations.get(language), language, text)
            _show_contest(outcome, language, text)
        case client.SignInFailed():
            st.error(text["decision.sign_in_failed"])
        case client.Unavailable():
            st.error(text["decision.unavailable"])


def _show_explanation(
    explanation: client.Explanation | None, language: str, text: dict[str, str]
) -> None:
    if explanation is None:
        st.warning(text["reasons.unavailable"])
        return
    st.subheader(text["reasons.heading"])
    if explanation.reasons:
        st.write(text["reasons.intro"])
        st.markdown("\n".join(f"- {reason.text}" for reason in explanation.reasons))
    else:
        st.write(text["reasons.none"])
    if because := text.get(f"because.{explanation.decided_because}"):
        st.write(text["because.intro"].format(point=because))
    st.subheader(text["alternatives.heading"])
    if not explanation.alternatives:
        # An answer that this page does not know yet is no reason to claim that nothing helps.
        st.write(text.get(f"alternatives.{explanation.search}", text["alternatives.unavailable"]))
        return
    st.write(text["alternatives.intro"])
    st.markdown(
        "\n".join(
            f"- {_describe(alternative.changes, language, text)}"
            for alternative in explanation.alternatives
        )
    )
    st.write(text["alternatives.others"])
    st.write(f"**{text['alternatives.no_promise']}**")


def _show_contest(view: client.DecisionView, language: str, text: dict[str, str]) -> None:
    """Offer a second look, or say what became of it."""
    if view.contest is not None:
        st.subheader(text["contest.heading"])
        day = format_date(view.contest.made_at, language)
        st.write(text[f"contest.{view.contest.state}"].format(day=day))
        return
    if view.status != "not_approved":
        return
    st.subheader(text["contest.heading"])
    st.write(text["contest.intro"])
    st.markdown("\n".join(f"1. {text[f'contest.steps.{step}']}" for step in range(1, 4)))
    with st.container(gap="xsmall"):
        st.text_area(text["contest.statement.label"], key="statement", max_chars=2_000)
        st.caption(text["contest.statement.hint"])
    if st.session_state.get("contest_failed"):
        st.error(text["contest.failed"])
    st.button(text["contest.send"], key="contest", on_click=_start_contest)


def _start_contest() -> None:
    st.session_state.contesting = st.session_state.statement


def _describe(changes: client.Changes, language: str, text: dict[str, str]) -> str:
    """Put one alternative into words, with both changes in one line if there are two."""
    parts = {"latest_payment": changes.latest_payment, "months_late": changes.months_late}
    return text["alternatives.and"].join(
        text[f"alternatives.{name}"].format(
            before=format_number(change.before, language), to=format_number(change.to, language)
        )
        for name, change in parts.items()
        if change is not None
    )


def _start_sign_in() -> None:
    state = st.session_state
    # Both are printed in capitals and without spaces, but people type and copy them differently.
    written = {name: "".join(state[name].split()).upper() for name in CREDENTIALS}
    state.sign_in = {name: value for name, value in written.items() if value}
    state.pop("decision", None)
    state.pop("contest_failed", None)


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
