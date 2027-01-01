"""Interface text exists in both languages, and numbers mean the same in both."""

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from glassbox.api.replay import Aspect, Obstacle
from glassbox.config import load_feature_registry, load_sample_accounts
from glassbox.domain import (
    Attribute,
    CaseState,
    Category,
    Check,
    GateResult,
    Lane,
    ScoreFlag,
    Stage,
    Verdict,
)
from glassbox.fairness.groups import names_of
from glassbox.ui.staff_reviews import CATEGORIES, FILTERS, VERDICTS
from glassbox.ui.text import (
    LANGUAGES,
    format_date,
    format_number,
    load_text,
    parse_number,
    rewrite_number,
)

LOCALES = Path(__file__).parents[2] / "locales"

# Spec section 13.1: words that do not appear on the pages of an applicant
BANNED = {
    "en": "probability probabilities shap model models lane lanes threshold thresholds".split(),
    "de": "wahrscheinlich shap modell schwelle lane threshold".split(),
}


@pytest.mark.parametrize("prefix", ["", "staff."])
def test_both_languages_have_the_same_texts(prefix: str) -> None:
    english, german = (load_text(f"{prefix}{language}", LOCALES) for language in LANGUAGES)

    assert english.keys() == german.keys()
    assert all(isinstance(text, str) and text.strip() for text in english.values())
    assert all(isinstance(text, str) and text.strip() for text in german.values())


@pytest.mark.parametrize("language", LANGUAGES)
def test_applicants_see_no_jargon(language: str) -> None:
    # English words are compared whole, so that "planet" does not count as "lane".
    # German joins words, so the beginning is enough.
    end = r"\b" if language == "en" else ""
    banned = re.compile(rf"\b({'|'.join(BANNED[language])}){end}", re.IGNORECASE)

    found = {key: text for key, text in load_text(language, LOCALES).items() if banned.search(text)}

    assert found == {}


@pytest.mark.parametrize(
    ("written", "language", "value"),
    [
        ("12000", "en", 12_000),
        (" 12,000 ", "en", 12_000),
        ("1,234,567.89", "en", 1_234_567.89),
        ("-5", "en", -5),
        ("12000", "de", 12_000),
        ("12.000", "de", 12_000),
        ("1.234.567,89", "de", 1_234_567.89),
        ("2,5", "de", 2.5),
    ],
)
def test_numbers_are_read_in_the_language_of_the_page(
    written: str, language: str, value: float
) -> None:
    assert parse_number(written, language) == value


@pytest.mark.parametrize(
    ("written", "language"),
    [
        ("12.000", "en"),  # Twelve thousand for a German reader, twelve for an English one
        ("12,000", "de"),
        ("1,5", "en"),
        ("12,00,000", "en"),
        ("twelve", "en"),
        ("nan", "en"),
        ("1e5", "en"),
        ("12 000", "de"),
        ("", "de"),
    ],
)
def test_text_that_is_not_clearly_a_number_is_never_guessed(written: str, language: str) -> None:
    assert parse_number(written, language) == written


@pytest.mark.parametrize("written", ["12,000", "1,234.5", "2.5", "12000", "-3"])
def test_a_number_keeps_its_value_when_the_language_changes(written: str) -> None:
    german = rewrite_number(written, "en", "de")

    assert parse_number(german, "de") == parse_number(written, "en")
    assert rewrite_number(german, "de", "en") == written


def test_amounts_are_written_in_the_language_of_the_page() -> None:
    assert [format_number(8_500, language) for language in LANGUAGES] == ["8,500", "8.500"]
    assert format_number(-1_234_567.6, "de") == "-1.234.568"


def test_dates_are_written_in_the_language_of_the_page() -> None:
    day = datetime(2027, 3, 5, tzinfo=UTC)

    assert [format_date(day, language) for language in LANGUAGES] == ["5 March 2027", "05.03.2027"]


def test_no_page_turns_text_into_html() -> None:
    """What an applicant writes is shown to officers. A script in it must stay text."""
    pages = (LOCALES.parent / "src/glassbox/ui").rglob("*.py")

    assert [page.name for page in pages if "unsafe_allow_html" in page.read_text("utf-8")] == []


def test_the_staff_texts_leave_those_of_the_applicants_alone() -> None:
    assert not load_text("en", LOCALES).keys() & load_text("staff.en", LOCALES).keys()


def test_the_staff_pages_name_everything_the_service_can_say() -> None:
    texts = load_text("staff.en", LOCALES)
    registry = load_feature_registry(LOCALES.parent / "configs/features.yaml")

    assert {name for name in texts if name.startswith("features.")} == {
        f"features.{feature.name}" for feature in registry.features
    }
    assert {f"category.{name}" for name in CATEGORIES} == {f"category.{name}" for name in Category}
    assert set(VERDICTS) == set(Verdict)
    assert set(FILTERS["flag"]) == set(ScoreFlag)
    assert set(FILTERS["stage"]) == set(Stage)
    assert set(FILTERS["lane"]) == set(Lane) - {Lane.AUTO_APPROVE}
    needed = [f"category.{name}" for name in CATEGORIES] + [f"verdict.{name}" for name in VERDICTS]
    needed += [f"queue.{name}.{value}" for name, values in FILTERS.items() for value in values]
    needed += [f"case.flag.{flag}" for flag in ScoreFlag]
    needed += [f"assessment.lane.{lane}" for lane in FILTERS["lane"]]
    needed += [f"audit.state.{state}" for state in CaseState]
    needed += [f"audit.aspect.{aspect}" for aspect in Aspect]
    needed += [f"audit.obstacle.{obstacle}" for obstacle in Obstacle]
    needed += [f"queue.lane.{lane}" for lane in Lane]
    needed += [f"model.checks.{check}" for check in Check]
    needed += [f"model.result.{result}" for result in GateResult]
    needed += [f"model.attribute.{attribute}" for attribute in Attribute]
    needed += [f"groups.{name}" for attribute in Attribute for name in names_of(attribute)]
    assert set(needed) <= texts.keys()


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_category_has_a_text_for_applicants(language: str) -> None:
    texts = load_text(language, LOCALES)

    assert {f"because.{category}" for category in Category} <= texts.keys()


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_sample_account_has_a_name(language: str) -> None:
    accounts = load_sample_accounts(LOCALES.parent / "configs/sample_accounts.yaml").accounts
    named = {key for key in load_text(language, LOCALES) if key.startswith("accounts.")}

    assert named == {f"accounts.{account}" for account in accounts}


def test_text_that_is_not_a_number_stays_when_the_language_changes() -> None:
    assert rewrite_number("about 12.000", "en", "de") == "about 12.000"
