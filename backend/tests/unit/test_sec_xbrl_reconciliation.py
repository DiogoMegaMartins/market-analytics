from datetime import date
from decimal import Decimal

import pytest

from app.services.financial_data.sec_xbrl_reconciliation import (
    CompanyFactsObservation,
    FilingFactCandidate,
    FilingFactMatchStatus,
    match_company_facts_observation,
)


def observation(**overrides):
    values = {
        "cik": "789019",
        "accession_number": "0000789019-24-000010",
        "tag": "RevenueFromContractWithCustomerExcludingAssessedTax",
        "unit": "USD",
        "value": Decimal(245122000000),
        "start_date": date(2023, 7, 1),
        "end_date": date(2024, 6, 30),
        "decimals": "-6",
    }
    values.update(overrides)
    return CompanyFactsObservation(**values)


def candidate(**overrides):
    values = {
        "cik": "0000789019",
        "accession_number": "0000789019-24-000010",
        "concept_qname": (
            "{http://fasb.org/us-gaap/2024}"
            "RevenueFromContractWithCustomerExcludingAssessedTax"
        ),
        "unit_measures": ("{http://www.xbrl.org/2003/iso4217}USD",),
        "unit_numerator": (),
        "unit_denominator": (),
        "value": "245122000000",
        "decimals": "-6",
        "is_nil": False,
        "start_date": date(2023, 7, 1),
        "end_date": date(2024, 6, 30),
        "instant_date": None,
        "has_dimensions": False,
    }
    values.update(overrides)
    return FilingFactCandidate(**values)


def test_matches_exact_filing_fact_across_us_gaap_taxonomy_years():
    result = match_company_facts_observation(observation(), [candidate()])
    assert result.status == FilingFactMatchStatus.MATCH
    assert result.matched_candidate == candidate()


def test_preserves_ambiguity_when_multiple_contexts_match():
    consolidated = candidate()
    segment = candidate(has_dimensions=True)
    result = match_company_facts_observation(observation(), [consolidated, segment])
    assert result.status == FilingFactMatchStatus.AMBIGUOUS
    assert result.candidate_count == 2
    assert result.matched_candidate is None


def test_rejects_wrong_accession_even_when_other_fields_match():
    result = match_company_facts_observation(
        observation(), [candidate(accession_number="0000789019-24-000011")]
    )
    assert result.status == FilingFactMatchStatus.NO_MATCH


def test_rejects_wrong_period_and_wrong_unit():
    wrong_period = candidate(end_date=date(2024, 6, 29))
    wrong_unit = candidate(unit_measures=("{http://www.xbrl.org/2003/iso4217}EUR",))
    result = match_company_facts_observation(observation(), [wrong_period, wrong_unit])
    assert result.status == FilingFactMatchStatus.NO_MATCH


def test_applies_xbrl_decimals_rounding_interval():
    rounded = candidate(value="245122400000", decimals="-6")
    result = match_company_facts_observation(observation(), [rounded])
    assert result.status == FilingFactMatchStatus.MATCH


def test_rejects_value_outside_decimals_interval_and_nil_facts():
    too_far = candidate(value="245123000001", decimals="-6")
    nil = candidate(is_nil=True)
    result = match_company_facts_observation(observation(), [too_far, nil])
    assert result.status == FilingFactMatchStatus.NO_MATCH


def test_rejects_custom_taxonomy_and_unsupported_units():
    custom = candidate(
        concept_qname=(
            "{https://example.com/custom/2024}"
            "RevenueFromContractWithCustomerExcludingAssessedTax"
        )
    )
    result = match_company_facts_observation(observation(), [custom])
    assert result.status == FilingFactMatchStatus.NO_MATCH

    unsupported = match_company_facts_observation(
        observation(unit="USD/widgets"), [candidate()]
    )
    assert unsupported.status == FilingFactMatchStatus.NO_MATCH


def test_matches_instant_period_without_start_date():
    instant_observation = observation(
        tag="Assets",
        start_date=None,
        value=Decimal(512000000000),
    )
    instant_candidate = candidate(
        concept_qname="{http://fasb.org/us-gaap/2024}Assets",
        value="512000000000",
        start_date=None,
        end_date=None,
        instant_date=date(2024, 6, 30),
    )
    result = match_company_facts_observation(instant_observation, [instant_candidate])
    assert result.status == FilingFactMatchStatus.MATCH


def test_keeps_single_dimensional_context_unresolved_until_scope_policy_exists():
    result = match_company_facts_observation(
        observation(), [candidate(has_dimensions=True)]
    )
    assert result.status == FilingFactMatchStatus.AMBIGUOUS
    assert result.candidate_count == 1
    assert result.reason == "DIMENSIONAL_SCOPE_UNRESOLVED"


@pytest.mark.parametrize(
    ("tag", "value"),
    [
        ("NetCashProvidedByUsedInOperatingActivities", "180"),
        ("PaymentsToAcquirePropertyPlantAndEquipment", "50"),
        ("PaymentsToAcquirePropertyPlantAndEquipment", "-50"),
    ],
)
def test_matches_operating_cash_flow_and_capex_without_changing_reported_sign(
    tag: str, value: str
) -> None:
    source = observation(tag=tag, value=Decimal(value))
    filing_fact = candidate(
        concept_qname=f"{{http://fasb.org/us-gaap/2024}}{tag}",
        value=value,
    )

    result = match_company_facts_observation(source, [filing_fact])

    assert result.status == FilingFactMatchStatus.MATCH
    assert result.matched_candidate == filing_fact



def test_rejects_wrong_cik_even_when_accession_and_values_match():
    result = match_company_facts_observation(
        observation(), [candidate(cik="0000000001")]
    )
    assert result.status == FilingFactMatchStatus.NO_MATCH
    assert result.reason == "NO_EXACT_FILING_FACT"


def test_duplicate_matching_occurrences_remain_ambiguous():
    occurrence = candidate()
    result = match_company_facts_observation(
        observation(), [occurrence, occurrence]
    )
    assert result.status == FilingFactMatchStatus.AMBIGUOUS
    assert result.candidate_count == 2
    assert result.reason == "MULTIPLE_CONTEXTS_OR_FACT_OCCURRENCES"
    assert result.matched_candidate is None


def test_does_not_match_duration_observation_to_instant_fact_or_vice_versa():
    duration_to_instant = match_company_facts_observation(
        observation(),
        [
            candidate(
                start_date=None,
                end_date=None,
                instant_date=date(2024, 6, 30),
            )
        ],
    )
    instant_to_duration = match_company_facts_observation(
        observation(start_date=None, tag="Assets"),
        [
            candidate(
                concept_qname="{http://fasb.org/us-gaap/2024}Assets",
                start_date=date(2023, 7, 1),
                end_date=date(2024, 6, 30),
                instant_date=None,
                value="245122000000",
            )
        ],
    )
    assert duration_to_instant.status == FilingFactMatchStatus.NO_MATCH
    assert instant_to_duration.status == FilingFactMatchStatus.NO_MATCH


@pytest.mark.parametrize("decimals", ["not-a-number", "NaN", "Infinity"])
def test_rejects_malformed_or_non_integer_decimals(decimals: str):
    result = match_company_facts_observation(
        observation(), [candidate(decimals=decimals)]
    )
    assert result.status == FilingFactMatchStatus.NO_MATCH


def test_infinite_decimals_requires_exact_numeric_equality():
    exact = match_company_facts_observation(
        observation(), [candidate(decimals="INF")]
    )
    inexact = match_company_facts_observation(
        observation(), [candidate(value="245122000000.01", decimals="INF")]
    )
    assert exact.status == FilingFactMatchStatus.MATCH
    assert inexact.status == FilingFactMatchStatus.NO_MATCH


@pytest.mark.parametrize(
    ("filing_value", "expected_status"),
    [
        ("245122500000", FilingFactMatchStatus.MATCH),
        ("245122500001", FilingFactMatchStatus.NO_MATCH),
        ("245121500000", FilingFactMatchStatus.MATCH),
        ("245121499999", FilingFactMatchStatus.NO_MATCH),
    ],
)
def test_decimals_tolerance_accepts_inclusive_boundary_only(
    filing_value: str, expected_status: FilingFactMatchStatus
):
    result = match_company_facts_observation(
        observation(), [candidate(value=filing_value, decimals="-6")]
    )
    assert result.status == expected_status


@pytest.mark.parametrize("decimals", ["inf", "Inf", "1_0", " 1", "1 "])
def test_rejects_non_xsd_decimals_lexical_values_from_persisted_candidates(
    decimals: str,
):
    result = match_company_facts_observation(
        observation(), [candidate(decimals=decimals)]
    )
    assert result.status == FilingFactMatchStatus.NO_MATCH


def test_rejects_candidate_with_decimals_exponent_that_overflows_tolerance():
    result = match_company_facts_observation(
        observation(), [candidate(decimals="-1000000000")]
    )
    assert result.status == FilingFactMatchStatus.NO_MATCH


def test_rejects_non_ascii_iso4217_unit_codes():
    for invalid_unit in ("ÅBC", "ΑΒΓ", "ＡＢＣ"):
        result = match_company_facts_observation(
            observation(unit=invalid_unit), [candidate()]
        )
        assert result.status == FilingFactMatchStatus.NO_MATCH
