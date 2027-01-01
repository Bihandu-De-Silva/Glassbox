"""The page in front of the real service, without a browser."""

from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from api_helpers import ACCOUNTS, HIGH_RISK, LOW_RISK, ROOT, Officer, reload
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from streamlit.testing.v1 import AppTest

from glassbox.config import Language, load_reason_texts
from glassbox.ui import client as ui_client
from glassbox.ui.text import format_date, load_text

EN = load_text("en", ROOT / "locales")
DE = load_text("de", ROOT / "locales")
ACCOUNT_LIST = [
    {"account_id": name, "history": history.model_dump(mode="json")}
    for name, history in ACCOUNTS.items()
]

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
    page.selectbox(key="account_id").select(application["account_id"])
    page.text_input(key="requested_limit").set_value(str(application["requested_limit"]))


def click(page: AppTest, key: str) -> None:
    page.button(key=key).click().run()
    assert not page.exception


def shown(page: AppTest) -> str:
    """Everything the page says, in one text."""
    elements = [*page.title, *page.header, *page.subheader, *page.markdown]
    elements += [*page.caption, *page.code]
    elements += [*page.error, *page.warning, *page.info, *page.success]
    titles = [box.proto.title for box in [*page.info, *page.success]]
    return "\n".join([*titles, *(str(element.value) for element in elements)])


def number_of_applications(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text("SELECT count(*) FROM applications")).scalar_one())


def answering(answer: Callable[[httpx2.Request], httpx2.Response]) -> httpx2.Client:
    """A service that knows the accounts and answers everything else like this."""

    def handle(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/v1/sample-accounts":
            return httpx2.Response(200, json=ACCOUNT_LIST)
        return answer(request)

    return httpx2.Client(base_url="http://service", transport=httpx2.MockTransport(handle))


def breaking(error: type[httpx2.TransportError]) -> httpx2.Client:
    def answer(_: httpx2.Request) -> httpx2.Response:
        raise error("planned")

    return answering(answer)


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
    assert "requested_limit" not in page.session_state
    assert EN[f"outcome.{status}.title"] in shown(page)
    reference, access_code = (block.value for block in page.code)

    click(page, "kept")
    assert access_code not in shown(page)
    assert access_code not in str(page.session_state["receipt"])

    later = open_page(client)
    later.text_input(key="reference").set_value(f" {reference.lower()} ")
    later.text_input(key="access_code").set_value(f"{access_code[:16]} {access_code[16:].lower()}")
    click(later, "show_decision")
    assert EN[f"outcome.{status}.detail"] in shown(later)
    assert reference in shown(later)


def explained(search: str, alternatives: Sequence[Mapping[str, Any]] = ()) -> httpx2.Client:
    """A service in which a person declined the application, with this explanation."""
    view = {
        "reference": "GBX-7K2M-9QPD",
        "status": "not_approved",
        "decision_id": "3f2b0c1e-0000-4000-8000-000000000000",
    }

    def answer(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            return httpx2.Response(200, json={"token": "t", "expires_in": 900})
        if not request.url.path.endswith("/explanation"):
            return httpx2.Response(200, json=view)
        texts = {"en": "A payment was late.", "de": "Eine Zahlung kam verspätet."}
        body = {
            "reasons": [{"code": "REPAYMENT_HISTORY", "text": texts[request.url.params["lang"]]}],
            "alternatives": [
                {"changes": changes, "note": "other_details_unchanged"} for changes in alternatives
            ],
            "search": search,
        }
        return httpx2.Response(200, json=body)

    return answering(answer)


def look_up(page: AppTest) -> None:
    page.text_input(key="reference").set_value("GBX-7K2M-9QPD")
    page.text_input(key="access_code").set_value("A" * 32)
    click(page, "show_decision")


def test_a_decline_shows_the_outcome_the_reasons_and_the_alternatives(open_page: OpenPage) -> None:
    payment = {"from": 500, "to": 8500}
    months = {"from": 2, "to": 0}
    changes = [{"latest_payment": payment}, {"latest_payment": payment, "months_late": months}]
    page = open_page(explained("found", changes))
    look_up(page)

    said = shown(page)
    assert EN["outcome.not_approved.title"] in said
    assert "- A payment was late." in said
    assert "- a latest payment of 8,500 instead of 500\n" in said
    assert "- a latest payment of 8,500 instead of 500, and 0 months behind instead of 2" in said
    assert "This is not a promise for a future application." in said
    assert [part.value for part in page.subheader] == [
        EN["reasons.heading"],
        EN["alternatives.heading"],
        EN["contest.heading"],
    ]

    # Without asking the service again
    page.segmented_control(key="language").set_value("de").run()
    assert not page.exception
    said = shown(page)
    assert DE["outcome.not_approved.title"] in said
    assert "- Eine Zahlung kam verspätet." in said
    assert "- eine letzte Zahlung von 8.500 statt 500 und 0 Monate im Rückstand statt 2" in said
    assert DE["alternatives.no_promise"] in said


@pytest.mark.parametrize("search", ["none_found", "none_found_in_time", "unavailable"])
def test_a_decline_without_alternatives_says_so_plainly(open_page: OpenPage, search: str) -> None:
    page = open_page(explained(search))
    look_up(page)

    said = shown(page)
    assert "- A payment was late." in said
    assert EN[f"alternatives.{search}"] in said
    assert EN["alternatives.no_promise"] not in said
    others = {"none_found", "none_found_in_time", "unavailable"} - {search}
    assert not any(EN[f"alternatives.{other}"] in said for other in others)


def test_an_unknown_result_of_the_search_is_not_called_none_found(open_page: OpenPage) -> None:
    page = open_page(explained("something_new"))
    look_up(page)

    assert EN["alternatives.unavailable"] in shown(page)


def test_the_real_explanation_of_a_decline_is_shown(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    fill_in(page, HIGH_RISK)
    click(page, "submit")
    reference, access_code = (block.value for block in page.code)

    def look() -> str:
        later = open_page(client)
        later.text_input(key="reference").set_value(reference)
        later.text_input(key="access_code").set_value(access_code)
        click(later, "show_decision")
        return shown(later)

    waiting = look()
    assert EN["outcome.in_review.title"] in waiting
    assert EN["outcome.not_approved.title"] not in waiting
    assert EN["reasons.intro"] not in waiting

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE decisions SET state = 'final_declined', reviewer_id = 'officer-1'")
        )
    declined = look()
    assert EN["outcome.not_approved.title"] in declined
    reasons = load_reason_texts(ROOT / "locales/reason_codes.yaml").reasons.values()
    english = [entry[Language.ENGLISH] for entry in reasons]
    assert any(entry.specific in declined or entry.general in declined for entry in english)
    assert EN["alternatives.unavailable"] not in declined


@pytest.mark.parametrize("verdict", ["approve", "decline"])
def test_an_applicant_asks_for_a_second_look(
    client: TestClient,
    engine: Engine,
    anna: Officer,
    ben: Officer,
    open_page: OpenPage,
    verdict: str,
) -> None:
    page = open_page(client)
    fill_in(page, HIGH_RISK)
    click(page, "submit")
    reference, access_code = (block.value for block in page.code)
    case = reload(engine, reference)
    assert anna.decide(case.id, "decline", category="credit_use").status_code == 200

    def look() -> AppTest:
        later = open_page(client)
        later.text_input(key="reference").set_value(reference)
        later.text_input(key="access_code").set_value(access_code)
        click(later, "show_decision")
        return later

    page = look()
    assert EN["because.intro"].format(point=EN["because.credit_use"]) in shown(page)
    if verdict == "approve":  # An empty statement is fine as well.
        page.text_area(key="statement").set_value("<script>alert(1)</script>")
    # The fields may change in between. The request still belongs to the case that is shown.
    page.text_input(key="reference").set_value("GBX-0000-0000")
    click(page, "contest")

    day = format_date(datetime.now(UTC), "en")
    assert EN["outcome.in_review.title"] in shown(page)
    assert EN["contest.waiting"].format(day=day) in shown(page)
    assert not page.text_area
    assert ben.decide(case.id, verdict).status_code == 200

    page = look()
    outcome, result = {
        "approve": ("approved", "overturned"),
        "decline": ("not_approved", "upheld"),
    }[verdict]
    assert EN[f"outcome.{outcome}.title"] in shown(page)
    assert EN[f"contest.{result}"].format(day=day) in shown(page)
    assert not page.text_area


def test_a_request_that_got_lost_keeps_the_text(
    open_page: OpenPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = open_page(explained("none_found"))
    look_up(page)
    page.text_area(key="statement").set_value("I was in hospital.")

    down = breaking(httpx2.ReadTimeout)
    monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(down))
    click(page, "contest")

    assert EN["contest.failed"] in shown(page)
    assert page.text_area(key="statement").value == "I was in hospital."


def test_wrong_answers_are_explained_beside_their_fields(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    page.text_input(key="requested_limit").set_value("60.000")
    click(page, "submit")

    messages = shown(page)
    assert EN["problems.float_type"] in messages
    assert EN["problems.missing"] in messages
    assert EN["apply.refused"] in page.error[0].value
    assert EN["fields.account_id.label"] in page.error[0].value
    assert page.text_input(key="requested_limit").value == "60.000"
    assert number_of_applications(engine) == 0


@pytest.mark.parametrize("code", ["unknown_account", "out_of_range"])
def test_an_account_that_cannot_be_judged_is_explained(open_page: OpenPage, code: str) -> None:
    problem = {"code": "invalid_request", "errors": [{"field": "account_id", "code": code}]}
    page = open_page(answering(lambda _: httpx2.Response(422, json=problem)))
    fill_in(page, LOW_RISK)
    click(page, "submit")

    assert EN[f"problems.{code}"] in shown(page)


def test_the_history_of_the_chosen_account_is_shown(open_page: OpenPage) -> None:
    page = open_page(breaking(httpx2.ConnectError))
    assert not page.table

    page.selectbox(key="account_id").select("SAMPLE-05").run()
    table = page.table[0].value
    assert table[EN["history.bill"]].tolist()[:2] == ["48,000", "46,000"]
    assert table[EN["history.months_late"]].tolist() == ["2", "1", "0", "0", "0", "0"]
    assert EN["history.simulated"] in shown(page)

    page.segmented_control(key="language").set_value("de").run()
    assert page.table[0].value[DE["history.bill"]].tolist()[:2] == ["48.000", "46.000"]
    assert page.selectbox(key="account_id").value == "SAMPLE-05"


def test_without_the_accounts_the_page_offers_to_try_again(
    client: TestClient, open_page: OpenPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("planned")

    page = open_page(httpx2.Client(base_url="http://x", transport=httpx2.MockTransport(refuse)))
    assert EN["apply.unavailable"] in shown(page)
    assert not page.selectbox

    monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(client))
    click(page, "reload")
    assert len(page.selectbox(key="account_id").options) == len(ACCOUNTS)


def test_an_empty_form_and_an_empty_sign_in_ask_for_answers(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    click(page, "submit")
    assert shown(page).count(EN["problems.missing"]) == 2

    page = open_page(client)
    click(page, "show_decision")
    assert shown(page).count(EN["problems.missing"]) == 2


def test_a_wrong_access_code_shows_nothing(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    page.text_input(key="reference").set_value("GBX-7K2M-9QPD")
    page.text_input(key="access_code").set_value("WRONG")
    click(page, "show_decision")

    assert EN["decision.sign_in_failed"] in shown(page)


def test_a_service_that_is_down_saved_nothing_and_the_answers_stay(open_page: OpenPage) -> None:
    page = open_page(breaking(httpx2.ConnectError))
    fill_in(page, LOW_RISK)
    click(page, "submit")

    assert EN["apply.not_saved"] in shown(page)
    assert page.text_input(key="requested_limit").value == str(LOW_RISK["requested_limit"])

    click(page, "show_decision")
    page.text_input(key="reference").set_value("GBX-7K2M-9QPD")
    click(page, "show_decision")
    assert EN["decision.unavailable"] in shown(page)


def test_sending_again_after_a_lost_answer_does_not_save_twice(
    client: TestClient, engine: Engine, open_page: OpenPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lose_the_answer(request: httpx2.Request) -> httpx2.Response:
        stored = client.post(request.url.path, content=request.content, headers=request.headers)
        assert stored.status_code == 201
        raise httpx2.ReadTimeout("planned")

    page = open_page(answering(lose_the_answer))
    fill_in(page, LOW_RISK)
    click(page, "submit")
    assert EN["apply.unsure"] in shown(page)
    assert EN["apply.not_saved"] not in shown(page)
    # Nothing to change until the answer is clear
    assert {box.key for box in page.text_input} == {"reference", "access_code"}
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
    fill_in(page, {**LOW_RISK, "account_id": "SAMPLE-02", "requested_limit": "-60,000"})
    click(page, "submit")
    page.segmented_control(key="language").set_value("de").run()
    assert DE["apply.unsure"] in shown(page)

    monkeypatch.setattr(ui_client, "connect", lambda _: nullcontext(client))
    click(page, "submit")

    assert DE["problems.greater_than"] in shown(page)
    assert page.text_input(key="requested_limit").value == "-60.000"
    assert page.selectbox(key="account_id").value == "SAMPLE-02"


def test_the_language_switch_keeps_the_answers(
    client: TestClient, engine: Engine, open_page: OpenPage
) -> None:
    page = open_page(client)
    fill_in(page, {**LOW_RISK, "requested_limit": "60,000.5"})
    page.run()

    page.segmented_control(key="language").set_value("de").run()

    assert not page.exception
    assert DE["apply.heading"] in shown(page)
    assert EN["apply.heading"] not in shown(page)
    assert page.text_input(key="requested_limit").value == "60.000,5"
    assert page.selectbox(key="account_id").value == LOW_RISK["account_id"]

    page.run()
    click(page, "submit")
    assert DE["receipt.heading"] in shown(page)


def test_the_page_asks_only_for_an_account_and_a_limit(open_page: OpenPage) -> None:
    page = open_page(breaking(httpx2.ConnectError))

    asked = {element.key for element in page.text_input}
    others = [*page.radio, *page.number_input, *page.date_input, *page.text_area]
    others += [*page.checkbox, *page.multiselect]

    assert asked == {"requested_limit", "reference", "access_code"}
    assert [box.key for box in page.selectbox] == ["account_id"]
    assert others == []


def test_the_banner_shows_in_demo_mode_only(
    open_page: OpenPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = breaking(httpx2.ConnectError)
    assert EN["page.demo_banner"] not in shown(open_page(service))

    monkeypatch.setenv("GLASSBOX_ENV", "demo")
    assert EN["page.demo_banner"] in shown(open_page(service))
