"""What the tests of the staff pages share: opening the page and signing in."""

from collections.abc import Callable
from contextlib import nullcontext

import httpx2
import pytest
from api_helpers import ROOT
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from glassbox.ui import client as ui_client
from glassbox.ui.text import load_text

FOLDER = ROOT / "locales"
EN = load_text("en", FOLDER) | load_text("staff.en", FOLDER)
DE = load_text("de", FOLDER) | load_text("staff.de", FOLDER)
PASSWORD = "a-password-for-tests"  # noqa: S105

SCRIPT = "from glassbox.ui.staff import show_staff_page; show_staff_page()"

SignIn = Callable[[str], AppTest]


def connect(monkeypatch: pytest.MonkeyPatch, http: httpx2.Client | TestClient) -> None:
    monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(http))


def open_staff_page() -> AppTest:
    page = AppTest.from_string(SCRIPT, default_timeout=30).run()
    assert not page.exception
    return page


def enter(page: AppTest, username: str, password: str) -> None:
    page.text_input(key="username").set_value(username)
    page.text_input(key="password").set_value(password)
    click(page, "sign_in")


def click(page: AppTest, key: str) -> None:
    page.button(key=key).click().run()
    assert not page.exception, page.exception


def shown(page: AppTest) -> str:
    """Everything the page says, in one text."""
    elements = [*page.title, *page.header, *page.subheader, *page.markdown, *page.text]
    elements += [*page.caption, *page.error, *page.warning, *page.info, *page.success]
    tables = [table.value.to_string() for table in page.table]
    labels = [button.label for button in page.button]
    return "\n".join([*labels, *(str(element.value) for element in elements), *tables])
