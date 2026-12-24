"""Strict, ambiguity-preserving matching of SEC Company Facts to filing XBRL facts."""

from __future__ import annotations  # noqa: I001

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, DecimalException, InvalidOperation
import re
from enum import StrEnum


US_GAAP_NAMESPACE_PREFIX = "http://fasb.org/us-gaap/"
ISO4217_NAMESPACE = "http://www.xbrl.org/2003/iso4217"
XBRLI_NAMESPACE = "http://www.xbrl.org/2003/instance"


class FilingFactMatchStatus(StrEnum):
    MATCH = "MATCH"
    AMBIGUOUS = "AMBIGUOUS"
    NO_MATCH = "NO_MATCH"


@dataclass(frozen=True)
class CompanyFactsObservation:
    cik: str
    accession_number: str
    tag: str
    unit: str
    value: Decimal
    start_date: date | None
    end_date: date
    decimals: str | None


@dataclass(frozen=True)
class FilingFactCandidate:
    cik: str
    accession_number: str
    concept_qname: str
    unit_measures: tuple[str, ...]
    unit_numerator: tuple[str, ...]
    unit_denominator: tuple[str, ...]
    value: str | None
    decimals: str | None
    is_nil: bool
    start_date: date | None
    end_date: date | None
    instant_date: date | None
    has_dimensions: bool


@dataclass(frozen=True)
class FilingFactMatchResult:
    status: FilingFactMatchStatus
    candidate_count: int
    matched_candidate: FilingFactCandidate | None = None
    reason: str | None = None


def _normalized_cik(value: str) -> str | None:
    digits = value.strip()
    if not digits.isdigit() or len(digits) > 10:
        return None
    return digits.zfill(10)


def _local_qname(value: str) -> tuple[str, str] | None:
    if not value.startswith("{") or "}" not in value:
        return None
    namespace, local = value[1:].split("}", 1)
    if not namespace or not local:
        return None
    return namespace, local


def _is_us_gaap_concept(qname: str, tag: str) -> bool:
    expanded = _local_qname(qname)
    return bool(
        expanded
        and expanded[0].startswith(US_GAAP_NAMESPACE_PREFIX)
        and expanded[1] == tag
    )


def _unit_measure(unit: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    parts = unit.split("/")
    if len(parts) > 2 or any(not part for part in parts):
        return None

    def expand(part: str) -> str | None:
        if part == "shares" or part == "pure":
            return f"{{{XBRLI_NAMESPACE}}}{part}"
        if len(part) == 3 and part.isalpha() and part.isupper():
            return f"{{{ISO4217_NAMESPACE}}}{part}"
        return None

    numerator = expand(parts[0])
    denominator = expand(parts[1]) if len(parts) == 2 else None
    if numerator is None or (len(parts) == 2 and denominator is None):
        return None
    return ((numerator,), (denominator,)) if denominator else ((numerator,), ())


def _unit_matches(observation_unit: str, candidate: FilingFactCandidate) -> bool:
    expected = _unit_measure(observation_unit)
    if expected is None:
        return False
    numerator, denominator = expected
    if denominator:
        return (
            candidate.unit_measures == ()
            and candidate.unit_numerator == numerator
            and candidate.unit_denominator == denominator
        )
    return (
        candidate.unit_numerator == ()
        and candidate.unit_denominator == ()
        and candidate.unit_measures == numerator
    )


def _value_matches(observation: CompanyFactsObservation, candidate: FilingFactCandidate) -> bool:
    if candidate.is_nil or candidate.value is None or candidate.decimals is None:
        return False
    try:
        filing_value = Decimal(candidate.value)
        if not filing_value.is_finite() or not observation.value.is_finite():
            return False
        if candidate.decimals == "INF":
            tolerance = Decimal(0)
        else:
            if not re.fullmatch(r"[+-]?[0-9]+", candidate.decimals):
                return False
            decimals = int(candidate.decimals)
            tolerance = Decimal(5) * (Decimal(10) ** Decimal(-decimals - 1))
    except (DecimalException, ValueError, TypeError):
        return False
    return abs(filing_value - observation.value) <= tolerance


def match_company_facts_observation(
    observation: CompanyFactsObservation,
    candidates: tuple[FilingFactCandidate, ...] | list[FilingFactCandidate],
) -> FilingFactMatchResult:
    """Match only on accession, CIK, US-GAAP concept, unit, period and value.

    Context dimensions are deliberately not used to select a candidate. If multiple
    contexts satisfy the source facts, the result remains AMBIGUOUS until a separately
    reviewed consolidated-scope policy is supplied.
    """
    cik = _normalized_cik(observation.cik)
    if cik is None:
        return FilingFactMatchResult(FilingFactMatchStatus.NO_MATCH, 0, reason="INVALID_CIK")

    eligible = [
        candidate
        for candidate in candidates
        if _normalized_cik(candidate.cik) == cik
        and candidate.accession_number == observation.accession_number
        and _is_us_gaap_concept(candidate.concept_qname, observation.tag)
        and _unit_matches(observation.unit, candidate)
        and (
            candidate.instant_date == observation.end_date
            if observation.start_date is None
            else candidate.start_date == observation.start_date
            and candidate.end_date == observation.end_date
        )
        and _value_matches(observation, candidate)
    ]

    if not eligible:
        return FilingFactMatchResult(
            FilingFactMatchStatus.NO_MATCH, 0, reason="NO_EXACT_FILING_FACT"
        )
    if len(eligible) != 1:
        return FilingFactMatchResult(
            FilingFactMatchStatus.AMBIGUOUS,
            len(eligible),
            reason="MULTIPLE_CONTEXTS_OR_FACT_OCCURRENCES",
        )
    if eligible[0].has_dimensions:
        return FilingFactMatchResult(
            FilingFactMatchStatus.AMBIGUOUS,
            1,
            reason="DIMENSIONAL_SCOPE_UNRESOLVED",
        )
    return FilingFactMatchResult(
        FilingFactMatchStatus.MATCH, 1, matched_candidate=eligible[0]
    )
