"""Reasons are what moved the model, in sentences that are true for the account."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from training import CONFIGS, ROOT, small_candidate

from glassbox.config import (
    ConfigError,
    Language,
    load_feature_registry,
    load_reason_texts,
)
from glassbox.config.features import ReasonGroup
from glassbox.domain import Contributions, Reason, ReasonCode
from glassbox.explain import (
    by_group,
    contributions,
    find_reasons,
    latest_status_decides,
    latest_status_share,
)
from glassbox.modeling.bundle import CreditModel

REGISTRY = load_feature_registry(CONFIGS / "features.yaml")
TEXTS = ROOT / "locales/reason_codes.yaml"
USUAL = {feature.name: 0.0 for feature in REGISTRY.features}


@pytest.fixture
def model() -> CreditModel:
    return small_candidate().result.model


@pytest.fixture
def cases() -> pd.DataFrame:
    return small_candidate().data.rows("policy")[0].head(200)


def explained(**groups: float) -> Contributions:
    """Contributions that give each group this sum, spread over its features."""
    by_feature = {}
    for feature in REGISTRY.features:
        members = [f for f in REGISTRY.features if f.reason_group is feature.reason_group]
        by_feature[feature.name] = groups[feature.reason_group.value] / len(members)
    return Contributions(base=-1.5, by_feature=by_feature)


def codes(contribution: Contributions, **features: float) -> list[ReasonCode]:
    row = pd.DataFrame([USUAL | features])
    return [reason.code for reason in find_reasons(contribution, row, REGISTRY)]


def test_contributions_add_up_to_the_raw_score(model: CreditModel, cases: pd.DataFrame) -> None:
    raw_scores = np.asarray(model.booster.predict(cases, raw_score=True))

    for position, expected in enumerate(raw_scores):
        found = contributions(model, cases.iloc[[position]])
        assert found.raw_score == pytest.approx(expected, abs=1e-6)
        assert found.base + sum(by_group(found, REGISTRY).values()) == pytest.approx(expected)


def test_contributions_agree_with_the_tree_explainer(
    model: CreditModel, cases: pd.DataFrame
) -> None:
    shap = pytest.importorskip("shap")
    expected = shap.TreeExplainer(model.booster).shap_values(cases)
    ours = [list(contributions(model, cases.iloc[[i]]).by_feature.values()) for i in range(50)]

    np.testing.assert_allclose(ours, np.asarray(expected)[:50], atol=1e-6)


def test_the_same_case_gives_the_same_reasons(model: CreditModel, cases: pd.DataFrame) -> None:
    for position in range(20):
        row = cases.iloc[[position]]
        first, second = (find_reasons(contributions(model, row), row, REGISTRY) for _ in "ab")
        assert first == second


def test_only_what_raised_the_risk_is_a_reason_largest_first() -> None:
    found = codes(explained(credit_use=0.2, payment_amount=-3, repayment_history=0.7))

    assert found == [ReasonCode.REPAYMENT_HISTORY, ReasonCode.CREDIT_USE]
    assert codes(explained(credit_use=-1, payment_amount=0, repayment_history=-1)) == []


@pytest.mark.parametrize(("small", "kept"), [(0.05, True), (0.0499, False)])
def test_a_reason_needs_five_percent_of_what_raised_the_risk(small: float, kept: bool) -> None:
    found = codes(explained(credit_use=1 - small, payment_amount=small, repayment_history=-1))

    assert (ReasonCode.PAYMENT_AMOUNT in found) is kept


def test_a_tie_has_a_fixed_order_despite_rounding() -> None:
    order = codes(explained(credit_use=0.3, payment_amount=0.3, repayment_history=0.3))

    assert order == codes(
        explained(credit_use=0.1 + 0.2, payment_amount=0.3, repayment_history=0.3)
    )
    assert order == [ReasonCode.CREDIT_USE, ReasonCode.PAYMENT_AMOUNT, ReasonCode.REPAYMENT_HISTORY]


def test_there_are_never_more_than_four_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    # The registry has three groups today, so one more limit shows that the rule works.
    monkeypatch.setattr("glassbox.explain.reasons.MOST_REASONS", 2)

    assert len(codes(explained(credit_use=1, payment_amount=1, repayment_history=1))) == 2


@pytest.mark.parametrize(
    ("group", "feature", "true_at", "false_at"),
    [
        (ReasonGroup.REPAYMENT_HISTORY, "months_with_delay", 1, 0),
        (ReasonGroup.CREDIT_USE, "limit_use", 0.5, 0.49),
        (ReasonGroup.PAYMENT_AMOUNT, "paid_share", 0.49, 0.5),
        (ReasonGroup.PAYMENT_AMOUNT, "paid_share", 0.49, float("nan")),
    ],
)
def test_a_fact_is_stated_only_when_it_holds(
    group: ReasonGroup, feature: str, true_at: float, false_at: float
) -> None:
    sums = {name.value: float(name is group) for name in ReasonGroup}

    for value, holds in ((true_at, True), (false_at, False)):
        row = pd.DataFrame([USUAL | {feature: value}])
        [reason] = find_reasons(explained(**sums), row, REGISTRY)
        assert reason.specific is holds


# One dominant input


@pytest.mark.parametrize(("share", "decides"), [(0.49, False), (0.5, False), (0.51, True)])
def test_an_officer_learns_when_one_input_is_more_than_half(share: float, decides: bool) -> None:
    by_feature = {"months_late": share, "limit_use": 1 - share, "paid_share": -5.0}
    found = Contributions(base=0.0, by_feature=by_feature)

    assert latest_status_share(found) == pytest.approx(share)
    assert latest_status_decides(found) is decides


def test_nothing_that_raised_the_risk_means_no_dominant_input() -> None:
    assert (
        latest_status_share(
            Contributions(base=0.0, by_feature={"months_late": -1.0, "limit_use": 0.0})
        )
        == 0
    )


# The sentences


def test_every_group_has_sentences_in_both_languages() -> None:
    texts = load_reason_texts(TEXTS)

    assert {group.value.upper() for group in ReasonGroup} == set(ReasonCode)
    assert texts.drafts == (Language.GERMAN,)
    sentences = [
        texts.sentence(Reason(code=code, specific=specific), language)
        for code in ReasonCode
        for language in Language
        for specific in (True, False)
    ]
    assert len(set(sentences)) == len(sentences)


def test_no_sentence_blames_or_uses_technical_words() -> None:
    texts = load_reason_texts(TEXTS)
    banned = (
        "you|your|fail|fault|bad|poor|irresponsib|score|model|probability|risk|algorithm|feature"
        "|sie|ihr|ihre|schuld|schlecht|versäum|modell|risiko|wahrscheinlichkeit|algorithmus"
    )

    for by_language in texts.reasons.values():
        for sentences in by_language.values():
            for sentence in (sentences.specific, sentences.general):
                assert not re.search(rf"\b({banned})", sentence, flags=re.IGNORECASE), sentence
                assert sentence.endswith(".")


def test_a_gap_in_the_catalogue_is_refused(tmp_path: Path) -> None:
    text = TEXTS.read_text(encoding="utf-8")
    file = tmp_path / "reason_codes.yaml"
    start = text.index("  CREDIT_USE:")
    file.write_text(text[:start] + text[text.index("  PAYMENT_AMOUNT:") :], encoding="utf-8")

    with pytest.raises(ConfigError, match="CREDIT_USE: no text in de, en"):
        load_reason_texts(file)
