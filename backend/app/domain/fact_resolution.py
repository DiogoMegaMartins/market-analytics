from datetime import date
from enum import StrEnum
from typing import TypeVar


class ResolutionPolicy(StrEnum):
    LATEST_RESTATED = "LATEST_RESTATED"
    AS_KNOWN_AT = "AS_KNOWN_AT"


T = TypeVar("T")


def eligible_by_policy(*, filed_at: date | None, policy: ResolutionPolicy, cutoff: date | None) -> bool:
    if policy == ResolutionPolicy.LATEST_RESTATED:
        return True
    if cutoff is None:
        raise ValueError("AS_KNOWN_AT requires an as_known_at cutoff date")
    # Unknown filing dates cannot be asserted to have been available by the cutoff.
    return filed_at is not None and filed_at <= cutoff


def select_latest_eligible(
    candidates: list[T],
    *,
    policy: ResolutionPolicy,
    cutoff: date | None,
    availability_attribute: str,
) -> T | None:
    """Select one filing version consistently for both temporal resolution policies."""
    eligible = [
        candidate for candidate in candidates
        if eligible_by_policy(
            filed_at=getattr(candidate, "filed_at"),
            policy=policy,
            cutoff=cutoff,
        )
    ]
    if not eligible:
        return None
    eligible.sort(
        key=lambda item: (
            getattr(item, "filed_at") or date.min,
            getattr(item, availability_attribute),
        ),
        reverse=True,
    )
    return eligible[0]
