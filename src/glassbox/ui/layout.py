"""What the pages of applicants and staff have in common."""

from collections.abc import Mapping

import streamlit as st

from glassbox.ui import client
from glassbox.ui.settings import UiSettings
from glassbox.ui.text import LANGUAGES, format_number, load_text

Texts = Mapping[str, dict[str, str]]

# Streamlit's own hints in a field, such as "Press Enter to apply", exist in English only.
# Its grey for captions has too little contrast.
_STYLE = """<style>
[data-testid="InputInstructions"] {display: none}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * {
  color: #595959; opacity: 1
}
</style>"""


def load_texts(*names: str) -> Texts:
    """Read the texts in every language, from `<name>.en.yaml` and so on, or from `en.yaml`."""
    return {
        language: {
            key: text
            for name in names
            for key, text in load_text(f"{name}.{language}" if name else language).items()
        }
        for language in LANGUAGES
    }


def choose_language(texts: Texts) -> str:
    browser = (st.context.locale or "").lower()
    preferred = "de" if browser.startswith("de") else "en"
    chosen = st.segmented_control(
        texts["en"]["page.language"],
        LANGUAGES,
        default=preferred,
        required=True,
        format_func=lambda code: texts[code]["page.language_name"],
        key="language",
        bind="query-params",
    )
    return chosen or preferred


def begin_page(title: str, language: str, text: Mapping[str, str], settings: UiSettings) -> None:
    """Set what surrounds the content, and show the title."""
    st.set_page_config(page_title=title, page_icon=":material/balance:")
    st.html(_STYLE)
    # Screen readers need the language. It is one of LANGUAGES, never text from outside.
    st.html(
        f"<script>document.documentElement.lang = '{language}'</script>",
        unsafe_allow_javascript=True,
    )
    if settings.env == "demo":
        st.warning(text["page.demo_banner"], icon=":material/science:")
    st.title(title)


def show_history(history: client.History, language: str, text: Mapping[str, str]) -> None:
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


def describe_changes(changes: client.Changes, language: str, text: Mapping[str, str]) -> str:
    """Put one alternative into words, with both changes in one line if there are two."""
    parts = {"latest_payment": changes.latest_payment, "months_late": changes.months_late}
    return text["alternatives.and"].join(
        text[f"alternatives.{name}"].format(
            before=format_number(change.before, language), to=format_number(change.to, language)
        )
        for name, change in parts.items()
        if change is not None
    )
