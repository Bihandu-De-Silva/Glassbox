"""Explain one decision completely, for the applicant, the staff and the record."""

import logging

import pandas as pd

from glassbox.domain import Explanation, Lane, Outcome, Score, ScoreFlag
from glassbox.explain.counterfactuals import Alternatives, find_alternatives
from glassbox.explain.reasons import contributions, find_reasons, latest_status_decides
from glassbox.features import build_features, winsorise
from glassbox.modeling.bundle import Bundle

# Flags of the request itself. Other payments do not remove them.
REQUEST_FLAGS = frozenset({ScoreFlag.LARGE_RAISE})

logger = logging.getLogger(__name__)


def explain_case(raw: pd.DataFrame, bundle: Bundle, score: Score, lane: Lane) -> Explanation:
    """Explain the decision about one account, given as the raw columns that were scored.

    A failed search for alternatives leaves the reasons intact.
    """
    model = bundle.model
    features = winsorise(build_features(raw, model.registry), model.registry, model.limits)
    explained = contributions(model, features)
    alternatives = _search(raw, bundle, score, lane)
    return Explanation(
        contributions=explained,
        reasons=find_reasons(explained, features, model.registry),
        outcome=alternatives.outcome,
        alternatives=alternatives.changes,
        latest_status_decides=latest_status_decides(explained),
    )


def _search(raw: pd.DataFrame, bundle: Bundle, score: Score, lane: Lane) -> Alternatives:
    if lane is Lane.AUTO_APPROVE:
        return Alternatives(Outcome.NOT_NEEDED)
    try:
        return find_alternatives(raw, bundle, score.flags & REQUEST_FLAGS)
    except Exception as error:
        # Only the type: a message could repeat values of the account.
        logger.error("the search for alternatives failed: %s", type(error).__name__)
        return Alternatives(Outcome.UNAVAILABLE)
