"""Persisted quarter derivation must honor filing cutoffs and retain lineage."""
import hashlib
import json
import os
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.financial_data import FinancialFact, FinancialFactLineage, NormalizedFinancialFact
from app.services.financial_data.quarter_derivation import FinancialQuarterDerivationService
from app.services.financial_data.sec_company_facts import SECCompanyFactsImportService

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


class QuarterlyRestatementSECClient:
    COMPANY_FACTS_URL = "https://example.test/api/xbrl/companyfacts/CIK{cik}.json"

    async def company_facts(self, cik: str):
        observations = [
            ("100", "2024-01-01", "2024-03-31", "2024-05-01", "Q1", "10-Q", "000001"),
            ("230", "2024-01-01", "2024-06-30", "2024-08-01", "Q2", "10-Q", "000002"),
            ("260", "2024-01-01", "2024-06-30", "2024-09-01", "Q2", "10-Q/A", "000003"),
            ("370", "2024-01-01", "2024-09-30", "2024-11-01", "Q3", "10-Q", "000004"),
            ("500", "2024-01-01", "2024-12-31", "2025-02-15", "FY", "10-K", "000005"),
        ]
        units = {"USD": [
            {"val": value, "start": start, "end": end, "filed": filed,
             "fy": 2024, "fp": period, "form": form,
             "accn": f"{cik}-24-{accession}"}
            for value, start, end, filed, period, form, accession in observations
        ]}
        payload = {"facts": {"us-gaap": {
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": units}
        }}}
        raw_text = json.dumps(payload, sort_keys=True)
        return payload, raw_text, hashlib.sha256(raw_text.encode()).hexdigest()


@pytest.mark.asyncio
async def test_quarter_service_persists_point_in_time_values_and_source_lineage():
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id = uuid4()
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    service = FinancialQuarterDerivationService()
    try:
        async with engine.begin() as connection:
            await connection.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Quarter PIT fixture', 'ACTIVE', now(), now())"
            ), {"id": company_id})

        async with factory() as session:
            imported = await SECCompanyFactsImportService(
                QuarterlyRestatementSECClient()
            ).import_company(session, company_id=company_id, cik=cik)
        assert imported["imported_facts"] == 5
        assert imported["normalized_facts"] == 5

        async with factory() as session:
            early = await service.derive_company_year(
                session, company_id=company_id, fiscal_year=2024,
                as_known_at=date(2024, 8, 15),
            )
            await session.commit()
        assert early["created_quarters"] == 1

        async with factory() as session:
            early_q2 = await session.scalar(select(NormalizedFinancialFact).where(
                NormalizedFinancialFact.company_id == company_id,
                NormalizedFinancialFact.origin == "DERIVED",
                NormalizedFinancialFact.fiscal_period == "Q2",
            ))
            assert early_q2.value == Decimal("130")
            assert early_q2.filed_at == date(2024, 8, 1)
            repeated = await service.derive_company_year(
                session, company_id=company_id, fiscal_year=2024,
                as_known_at=date(2024, 8, 15),
            )
            await session.commit()
        assert repeated["created_quarters"] == 0

        async with factory() as session:
            later = await service.derive_company_year(
                session, company_id=company_id, fiscal_year=2024,
                as_known_at=date(2025, 3, 1),
            )
            await session.commit()
        assert later["created_quarters"] == 3

        async with factory() as session:
            derived = list((await session.scalars(select(NormalizedFinancialFact).where(
                NormalizedFinancialFact.company_id == company_id,
                NormalizedFinancialFact.origin == "DERIVED",
                NormalizedFinancialFact.fiscal_year == 2024,
            ))).all())
            latest = {}
            for row in derived:
                if row.fiscal_period not in latest or row.filed_at > latest[row.fiscal_period].filed_at:
                    latest[row.fiscal_period] = row
            assert latest["Q2"].value == Decimal("160")
            assert latest["Q3"].value == Decimal("110")
            assert latest["Q4"].value == Decimal("130")
            assert latest["Q2"].filed_at == date(2024, 9, 1)

            edges = list((await session.scalars(select(FinancialFactLineage).where(
                FinancialFactLineage.normalized_fact_id == latest["Q2"].id
            ))).all())
            assert {edge.role for edge in edges} == {"MINUEND", "SUBTRAHEND"}
            sources = list((await session.scalars(select(FinancialFact).where(
                FinancialFact.id.in_([edge.source_fact_id for edge in edges])
            ))).all())
            assert {fact.filed_at for fact in sources} == {
                date(2024, 5, 1), date(2024, 9, 1)
            }

            repeated = await service.derive_company_year(
                session, company_id=company_id, fiscal_year=2024,
                as_known_at=date(2025, 3, 1),
            )
            await session.commit()
        assert repeated["created_quarters"] == 0
    finally:
        await engine.dispose()
