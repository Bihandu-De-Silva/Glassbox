"""The sentences for each reason, read from `locales/reason_codes.yaml`."""

from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from glassbox.config.files import load_yaml
from glassbox.domain import Reason, ReasonCode


class Language(StrEnum):
    ENGLISH = "en"
    GERMAN = "de"


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Sentences(_Entry):
    specific: str = Field(min_length=1)
    general: str = Field(min_length=1)


class ReasonTexts(_Entry):
    drafts: tuple[Language, ...]
    reasons: dict[ReasonCode, dict[Language, Sentences]]

    @model_validator(mode="after")
    def _nothing_is_missing(self) -> Self:
        for code in ReasonCode:
            if missing := sorted(set(Language) - self.reasons.get(code, {}).keys()):
                raise ValueError(f"{code}: no text in {', '.join(missing)}")
        return self

    def sentence(self, reason: Reason, language: Language) -> str:
        """Return what an applicant reads."""
        sentences = self.reasons[reason.code][language]
        return sentences.specific if reason.specific else sentences.general


def load_reason_texts(path: Path) -> ReasonTexts:
    """Read and check the catalogue. The service does not start with a gap in it."""
    return load_yaml(path, ReasonTexts)
