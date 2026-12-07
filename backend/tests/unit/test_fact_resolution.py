from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from app.domain.fact_resolution import (
    ResolutionPolicy,
    eligible_by_policy,
    select_latest_eligible,
)


def _fact(filed_at, retrieved_at):
    return SimpleNamespace(filed_at=filed_at, retrieved_at=retrieved_at)


def test_latest_restate_selects_latest_amendment():
    original = _fact(date(2024, 2, 1), datetime(2024, 2, 2, tzinfo=timezone.utc))
    amendment = _fact(date(2024, 4, 1), datetime(2024, 4, 2, tzinfo=timezone.utc))
    selected = select_latest_eligible(
        [original, amendment],
        policy=ResolutionPolicy.LATEST_RESTATED,
        cutoff=None,
        availability_attribute="retrieved_at",
    )
    assert selected is amendment


def test_as_known_at_selects_latest_filing_available_by_cutoff():
    original = _fact(date(2024, 2, 1), datetime(2024, 2, 2, tzinfo=timezone.utc))
    amendment = _fact(date(2024, 4, 1), datetime(2024, 4, 2, tzinfo=timezone.utc))
    selected = select_latest_eligible(
        [original, amendment],
        policy=ResolutionPolicy.AS_KNOWN_AT,
        cutoff=date(2024, 3, 31),
        availability_attribute="retrieved_at",
    )
    assert selected is original


def test_as_known_at_excludes_unknown_and_future_filing_dates():
    unknown = _fact(None, datetime(2024, 1, 1, tzinfo=timezone.utc))
    future = _fact(date(2025, 1, 2), datetime(2025, 1, 3, tzinfo=timezone.utc))
    selected = select_latest_eligible(
        [unknown, future],
        policy=ResolutionPolicy.AS_KNOWN_AT,
        cutoff=date(2024, 12, 31),
        availability_attribute="retrieved_at",
    )
    assert selected is None


def test_same_filing_date_uses_retrieval_timestamp_as_tiebreaker():
    earlier = _fact(date(2024, 3, 1), datetime(2024, 3, 2, tzinfo=timezone.utc))
    later = _fact(date(2024, 3, 1), datetime(2024, 3, 3, tzinfo=timezone.utc))
    selected = select_latest_eligible(
        [earlier, later],
        policy=ResolutionPolicy.LATEST_RESTATED,
        cutoff=None,
        availability_attribute="retrieved_at",
    )
    assert selected is later


def test_as_known_at_requires_cutoff():
    with pytest.raises(ValueError):
        eligible_by_policy(filed_at=None, policy=ResolutionPolicy.AS_KNOWN_AT, cutoff=None)


def test_as_known_at_cutoff_is_inclusive_for_filing_date():
    filing = _fact(date(2024, 3, 31), datetime(2024, 4, 1, tzinfo=timezone.utc))
    selected = select_latest_eligible(
        [filing],
        policy=ResolutionPolicy.AS_KNOWN_AT,
        cutoff=date(2024, 3, 31),
        availability_attribute="retrieved_at",
    )
    assert selected is filing


def test_point_in_time_can_use_normalized_fact_availability_timestamp():
    earlier = SimpleNamespace(
        filed_at=date(2024, 3, 1),
        available_at=datetime(2024, 3, 2, tzinfo=timezone.utc),
    )
    later = SimpleNamespace(
        filed_at=date(2024, 3, 1),
        available_at=datetime(2024, 3, 3, tzinfo=timezone.utc),
    )
    selected = select_latest_eligible(
        [earlier, later],
        policy=ResolutionPolicy.LATEST_RESTATED,
        cutoff=None,
        availability_attribute="available_at",
    )
    assert selected is later
