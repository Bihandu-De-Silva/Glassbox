"""Say why a decision came out as it did, and what would have changed it."""

from glassbox.explain.case import explain_case
from glassbox.explain.counterfactuals import Alternatives, find_alternatives
from glassbox.explain.reasons import (
    by_group,
    contributions,
    explain_all,
    find_reasons,
    latest_status_decides,
    latest_status_share,
    reasons_of,
)

__all__ = [
    "Alternatives",
    "by_group",
    "contributions",
    "explain_all",
    "explain_case",
    "find_alternatives",
    "find_reasons",
    "latest_status_decides",
    "latest_status_share",
    "reasons_of",
]
