"""Turn a probability into a lane, and hold the case state machine."""

from glassbox.policy.lanes import decide, flag_request

__all__ = ["decide", "flag_request"]
