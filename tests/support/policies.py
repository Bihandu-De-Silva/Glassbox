"""A policy with round thresholds, for tests that do not train a model."""

from glassbox.config import PolicySettings
from glassbox.config.policy import Derivation

POLICY = PolicySettings(
    version="test",
    margin=0.10,
    loss_given_default=0.45,
    borderline_share=0.10,
    max_auto_raise=0.5,
    t_low=0.15,
    t_high=0.22,
    derivation=Derivation(split="policy", rows=1_000, share_between=0.10),
)
