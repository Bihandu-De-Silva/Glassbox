"""The page in front of the real service, without a browser."""

from collections.abc import Callable
from contextlib import nullcontext

import httpx2
import pytest
from api_helpers import HIGH_RISK, LOW_RISK, ROOT
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from streamlit.testing.v1 import AppTest

from glassbox.ui import client as ui_client
from glassbox.ui.text import load_text

EN = load_text("en", ROOT / "locales")
DE = load_text("de", ROOT / "locales")
NUMBERS = ("requested_amount", "goods_price", "annuity", "income", "years_employed")

OpenPage = Callable[[httpx2.Client], AppTest]


@pytest.fixture
def open_page(monkeypatch: pytest.MonkeyPatch) -> OpenPage:
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("GLASSBOX_ENV", "production")  # Wins over a .env file on this machine.

    def open_page(http: httpx2.Client) -> AppTest:
        monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(http))
        page = AppTest.from_file(str(ROOT / "src/glassbox/ui/app.py"), default_timeout=30).run()
        assert not page.exception
        return page

    return open_page


def fill_in(page: AppTest, application: dict[str, object]) -> None:
    page.radio(key="contract_type").set_value(application["contract_type"])
    for name in NUMBERS:
        page.text_input(key=name).set_value(str(application[name]))


def click(page: AppTest, key: str) -> None:
    page.button(key=key).click().run()
    assert not page.exception


def shown(page: AppTest) -> str:
    """Everything the page says, in one text."""
    elements = [*page.title, *page.header, *page.markdown, *page.caption, *page.code]
    elements += [*page.error, *page.warning, *page.info, *page.success]
    titles = [box.proto.title for box in [*page.info, *page.success]]
    return "\n".join([*titles, *(str(element.value) for element in elements)])


def number_of_applications(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text("SELECT count(*) FROM applications")).scalar_one())


def breaking(error: type[httpx2.TransportError]) -> httpx2.Client:
    def answer(_: httpx2.Request) -> httpx2.Response:
        raise error("planned")

    return httpx2.Client(base_url="http://service", transport=httpx2.MockTransport(answer))


@pytest.mark.parametrize(
    ("application", "status"), [(LOW_RISK, "approved"), (HIGH_RISK, "in_review")]
)
def test_an_applicant_applies_and_sees_the_status_later(
    client: TestClient,
    engine: Engine,
    open_page: OpenPage,
    application: dict[str, object],
    status: str,
) -> None:
    page = open_page(client)
    fill_in(page, application)
    click(page, "submit")

    assert EN["receipt.heading"] in shown(page)
    assert "income" not in page.session_state
    assert EN[f"outcome.{status}.title"] in shown(page)
    reference, access_code = (block.value for block in page.code)

    click(page, "kept")
    assert access_code not in shown(page)
    assert access_code not in str(page.session_state["receipt"])

    later = open_page(client)
    later.text_input(key="reference").set_value(f" {reference.lower()} ")
    later.text_input(key="access_code").set_value(f"{access_code[:16]} {access_code[16:].lower()}")
    click(later, "show_status")
    assert EN[f"outcome.{status}.detail"] in shown(later)
    assert reference in shown(later)


def test_a_confirmed_decline_is_shown_as_not_approved(open_page: OpenPage) -> None:
    def answer(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            return httpx2.Response(200, json={"token": "t", "expires_in": 900})
        view = {"reference": "GBX-7K2M-9QPD", "status": "not_approved"}
        return httpx2.Response(200, json=view)

    http = httpx2.Client(base_url="http://service", transport=httpx2.MockTransport(answer))
    page = open_page(http)
    page.text_input(key="reference").set_value("GBX-7K2M-9QPD")
    page.text_input(key="access_code").set_value("A" * 32)
    click(page, "show_status")

    assert EN["outcome.not_approved.title"] in shown(page)


def test_wrong_answers_are_explained_beside_their_fields(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    fill_in(page, {**LOW_RISK, "requested_amount": "12.000", "annuity": "-1", "income": ""})
    click(page, "submit")

    messages = shown(page)
    assert EN["problems.float_type"] in messages
    assert EN["problems.greater_than"] in messages
    assert EN["problems.missing"] in messages
    assert EN["apply.refused"] in page.error[0].value
    assert EN["fields.income.label"] in page.error[0].value
    assert EN["fields.goods_price.label"] not in page.error[0].value
    assert page.text_input(key="requested_amount").value == "12.000"
    assert number_of_applications(engine) == 0


def test_amounts_that_do_not_fit_together_are_explained(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    fill_in(page, {**LOW_RISK, "income": 1})
    click(page, "submit")

    assert EN["problems.out_of_range"] in shown(page)


def test_an_empty_form_and_an_empty_sign_in_ask_for_answers(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    click(page, "submit")
    assert shown(page).count(EN["problems.missing"]) == 4  # Two of the six fields are optional.

    page = open_page(client)
    click(page, "show_status")
    assert shown(page).count(EN["problems.missing"]) == 2


def test_a_wrong_access_code_shows_nothing(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    page.text_input(key="reference").set_value("GBX-7K2M-9QPD")
    page.text_input(key="access_code").set_value("WRONG")
    click(page, "show_status")

    assert EN["status.sign_in_failed"] in shown(page)


def test_a_service_that_is_down_saved_nothing_and_the_answers_stay(open_page: OpenPage) -> None:
    page = open_page(breaking(httpx2.ConnectError))
    fill_in(page, LOW_RISK)
    click(page, "submit")

    assert EN["apply.not_saved"] in shown(page)
    assert page.text_input(key="income").value == str(LOW_RISK["income"])

    click(page, "show_status")
    page.text_input(key="reference").set_value("GBX-7K2M-9QPD")
    click(page, "show_status")
    assert EN["status.unavailable"] in shown(page)


def test_sending_again_after_a_lost_answer_does_not_save_twice(
    client: TestClient, engine: Engine, open_page: OpenPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lose_the_answer(request: httpx2.Request) -> httpx2.Response:
        stored = client.post(request.url.path, content=request.content, headers=request.headers)
        assert stored.status_code == 201
        raise httpx2.ReadTimeout("planned")

    transport = httpx2.MockTransport(lose_the_answer)
    page = open_page(httpx2.Client(base_url="http://service", transport=transport))
    fill_in(page, LOW_RISK)
    click(page, "submit")
    assert EN["apply.unsure"] in shown(page)
    assert EN["apply.not_saved"] not in shown(page)
    assert list(page.radio) == []  # Nothing to change until the answer is clear
    assert page.button(key="submit").label == EN["apply.retry"]

    # Down now, which says nothing about the first request.
    monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(breaking(httpx2.ConnectError)))
    click(page, "submit")
    assert EN["apply.unsure"] in shown(page)
    assert EN["apply.not_saved"] not in shown(page)

    monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(client))
    click(page, "submit")
    assert EN["receipt.heading"] in shown(page)
    assert number_of_applications(engine) == 1


def test_answers_come_back_when_a_repeated_request_is_refused(
    client: TestClient, engine: Engine, open_page: OpenPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = open_page(breaking(httpx2.ReadTimeout))
    fill_in(page, {**LOW_RISK, "income": "0", "goods_price": "50,000"})
    click(page, "submit")
    page.segmented_control(key="language").set_value("de").run()
    assert DE["apply.unsure"] in shown(page)

    monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(client))
    click(page, "submit")

    assert DE["problems.greater_than"] in shown(page)
    assert page.radio(key="contract_type").value == "cash"
    assert page.text_input(key="goods_price").value == "50.000"


def test_the_language_switch_keeps_the_answers(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    fill_in(page, {**LOW_RISK, "income": "400,000", "years_employed": "2.5"})
    page.run()

    page.segmented_control(key="language").set_value("de").run()

    assert not page.exception
    assert DE["apply.heading"] in shown(page)
    assert EN["apply.heading"] not in shown(page)
    assert page.text_input(key="income").value == "400.000"
    assert page.text_input(key="years_employed").value == "2,5"

    page.run()
    click(page, "submit")
    assert DE["receipt.heading"] in shown(page)


def test_the_page_asks_only_for_the_six_financial_fields(open_page: OpenPage) -> None:
    page = open_page(breaking(httpx2.ConnectError))

    asked = {element.key for element in [*page.radio, *page.text_input]}
    others = [*page.number_input, *page.selectbox, *page.date_input, *page.text_area]
    others += [*page.checkbox, *page.multiselect]

    assert asked == {"contract_type", *NUMBERS, "reference", "access_code"}
    assert others == []


def test_the_banner_shows_in_demo_mode_only(
    open_page: OpenPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = breaking(httpx2.ConnectError)
    assert EN["page.demo_banner"] not in shown(open_page(service))

    monkeypatch.setenv("GLASSBOX_ENV", "demo")
    assert EN["page.demo_banner"] in shown(open_page(service))
