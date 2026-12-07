from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.financial_data.quarter_derivation import derive_quarter


def _fact(value, *, period, fiscal_period, start, end, unit="USD", currency="USD",
          year=2024, company_id=None):
    return SimpleNamespace(
        id=uuid4(), company_id=company_id or uuid4(), metric_id="FIN.REVENUE",
        fiscal_year=year, unit=unit, currency=currency, value=Decimal(value),
        end_date=end, start_date=start, period_kind=period, fiscal_period=fiscal_period,
        source_fact_id=uuid4(), filed_at=date(year, 8, 1),
        available_at=datetime.now(UTC),
    )


def test_q2_is_ytd_minus_q1():
    company_id = uuid4()
    q1 = _fact("100", period="QUARTER", fiscal_period="Q1",
               start=date(2024, 1, 1), end=date(2024, 3, 31), company_id=company_id)
    q2_ytd = _fact("230", period="YTD", fiscal_period="Q2",
                   start=date(2024, 1, 1), end=date(2024, 6, 30), company_id=company_id)
    result = derive_quarter(metric_id="FIN.REVENUE", fiscal_year=2024,
                            fiscal_period="Q2", minuend=q2_ytd, subtrahend=q1)
    assert result.value == Decimal(130)
    assert result.start_date == date(2024, 4, 1)


def test_quarter_derivation_rejects_currency_mismatch():
    company_id = uuid4()
    ytd = _fact("230", period="YTD", fiscal_period="Q2",
                start=date(2024, 1, 1), end=date(2024, 6, 30),
                currency="USD", company_id=company_id)
    q1 = _fact("100", period="QUARTER", fiscal_period="Q1",
               start=date(2024, 1, 1), end=date(2024, 3, 31),
               currency="EUR", company_id=company_id)
    with pytest.raises(ValueError, match="currency"):
        derive_quarter(metric_id="FIN.REVENUE", fiscal_year=2024,
                       fiscal_period="Q2", minuend=ytd, subtrahend=q1)


def test_q2_rejects_quarter_value_mislabeled_as_ytd():
    company_id = uuid4()
    q1 = _fact("100", period="QUARTER", fiscal_period="Q1",
               start=date(2024, 1, 1), end=date(2024, 3, 31), company_id=company_id)
    incorrect = _fact("230", period="QUARTER", fiscal_period="Q2",
                      start=date(2024, 4, 1), end=date(2024, 6, 30), company_id=company_id)
    with pytest.raises(ValueError, match="minuend must be YTD Q2"):
        derive_quarter(metric_id="FIN.REVENUE", fiscal_year=2024,
                       fiscal_period="Q2", minuend=incorrect, subtrahend=q1)


def test_q3_rejects_mismatched_fiscal_periods():
    company_id = uuid4()
    q2_ytd = _fact("230", period="YTD", fiscal_period="Q2",
                   start=date(2024, 1, 1), end=date(2024, 6, 30), company_id=company_id)
    q3_ytd = _fact("370", period="YTD", fiscal_period="Q3",
                   start=date(2024, 2, 1), end=date(2024, 9, 30), company_id=company_id)
    with pytest.raises(ValueError, match="same fiscal-period start"):
        derive_quarter(metric_id="FIN.REVENUE", fiscal_year=2024,
                       fiscal_period="Q3", minuend=q3_ytd, subtrahend=q2_ytd)


def test_q4_requires_annual_minus_ytd_q3():
    company_id = uuid4()
    q3_ytd = _fact("370", period="YTD", fiscal_period="Q3",
                   start=date(2024, 1, 1), end=date(2024, 9, 30), company_id=company_id)
    annual = _fact("500", period="ANNUAL", fiscal_period="FY",
                   start=date(2024, 1, 1), end=date(2024, 12, 31), company_id=company_id)
    result = derive_quarter(metric_id="FIN.REVENUE", fiscal_year=2024,
                            fiscal_period="Q4", minuend=annual, subtrahend=q3_ytd)
    assert result.value == Decimal(130)
    assert result.start_date == date(2024, 10, 1)
