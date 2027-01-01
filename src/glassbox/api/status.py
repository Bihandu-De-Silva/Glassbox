"""What an applicant is told about where a case stands."""

from enum import StrEnum

from glassbox.domain import CaseState


class PublicStatus(StrEnum):
    """What an applicant sees. "Not approved" always means that a person has decided."""

    APPROVED = "approved"
    IN_REVIEW = "in_review"
    NOT_APPROVED = "not_approved"


def public_status(state: CaseState) -> PublicStatus:
    # Every state is listed, so that mypy reports a new one that is missing here.
    match state:
        case CaseState.FINAL_APPROVED:
            return PublicStatus.APPROVED
        case CaseState.SCORED | CaseState.IN_REVIEW | CaseState.CONTESTED:
            return PublicStatus.IN_REVIEW
        case CaseState.FINAL_DECLINED | CaseState.FINAL_UPHELD:
            return PublicStatus.NOT_APPROVED
