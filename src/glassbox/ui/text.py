"""Interface text and numbers in the language of the reader."""

import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

LANGUAGES = ("en", "de")
NOTHING = "\\-"  # In a table, where there is no value. A bare dash would become a bullet.
LOCALES = Path("locales")  # Like `configs`, relative to the folder the program is started from

_NUMBER = {
    "en": re.compile(r"-?([0-9]{1,3}(,[0-9]{3})+|[0-9]+)(\.[0-9]{1,2})?"),
    "de": re.compile(r"-?([0-9]{1,3}(\.[0-9]{3})+|[0-9]+)(,[0-9]{1,2})?"),
}
# Not from the system, whose language may be another one
_MONTHS = (
    "January February March April May June July August September October November December"
).split()
_SWAP_SEPARATORS = str.maketrans(",.", ".,")


def load_text(language: str, folder: Path = LOCALES) -> dict[str, str]:
    """Read one locale file. The key of a nested text joins the levels with dots."""
    content = yaml.safe_load((folder / f"{language}.yaml").read_text(encoding="utf-8"))
    return dict(_flatten(content))


def _flatten(content: dict[str, Any], prefix: str = "") -> list[tuple[str, str]]:
    entries = []
    for key, value in content.items():
        if isinstance(value, dict):
            entries += _flatten(value, f"{prefix}{key}.")
        else:
            entries.append((f"{prefix}{key}", value))
    return entries


def parse_number(written: str, language: str) -> float | str:
    """Read a number, or return the text unchanged, which the service then refuses.

    12.000 is twelve thousand in German and would be twelve in English. Three digits after the
    decimal separator are therefore not accepted: a wrong guess would change an application.
    """
    written = written.strip()
    if not _NUMBER[language].fullmatch(written):
        return written
    if language == "de":
        written = written.translate(_SWAP_SEPARATORS)
    return float(written.replace(",", ""))


def format_number(value: float, language: str) -> str:
    """Write an amount as readers of the language do: 8,500 or 8.500. Whole numbers only."""
    written = f"{value:,.0f}"
    return written if language == "en" else written.translate(_SWAP_SEPARATORS)


def rewrite_number(written: str, old: str, new: str) -> str:
    """Keep the meaning of a number when the reader changes the language."""
    if old == new or isinstance(parse_number(written, old), str):
        return written
    return written.translate(_SWAP_SEPARATORS)


def format_date(moment: datetime, language: str) -> str:
    if language == "de":
        return f"{moment:%d.%m.%Y}"
    return f"{moment.day} {_MONTHS[moment.month - 1]} {moment.year}"


def format_percent(share: float, language: str, digits: int = 0) -> str:
    """Write 0.125 as 12.5% or 12,5 %."""
    written = f"{share * 100:.{digits}f}"
    return f"{written}%" if language == "en" else f"{written.replace('.', ',')} %"


def format_decimal(value: float, language: str, digits: int = 3) -> str:
    written = f"{round(value, digits) + 0.0:.{digits}f}"  # Adding zero turns -0.0 into 0.0.
    return written if language == "en" else written.replace(".", ",")
