from app.providers.sec.client import SECClient
from app.services.financial_data.sec_company_facts import SEC_TAG_MAP, _as_date, _currency_for_unit


def test_cik_normalization_and_validation() -> None:
    assert SECClient.normalize_cik("789019") == "0000789019"
    try:
        SECClient.normalize_cik("abc")
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid CIK should fail")


def test_mapping_uses_ordered_revenue_alternatives() -> None:
    assert SEC_TAG_MAP["FIN.REVENUE"][0] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert len(SEC_TAG_MAP["FIN.REVENUE"]) > 1


def test_currency_detection_does_not_misclassify_shares() -> None:
    assert _currency_for_unit("USD") == "USD"
    assert _currency_for_unit("shares") is None
    assert _currency_for_unit("USD/shares") is None
    assert _currency_for_unit("usd") is None
    assert _currency_for_unit("ÅBC") is None
    assert _currency_for_unit("ΑΒΓ") is None
    assert _currency_for_unit("ＡＢＣ") is None
    assert _currency_for_unit("US1") is None



def test_company_facts_dates_require_calendar_date_lexical_form() -> None:
    from datetime import date

    assert _as_date("2024-01-31") == date(2024, 1, 31)
    assert _as_date("20240131") is None
    assert _as_date("2024-W05-3") is None
    assert _as_date("2024-1-31") is None
    assert _as_date("2024-01-31T00:00:00") is None
    assert _as_date(20240131) is None
    assert _as_date(None) is None
