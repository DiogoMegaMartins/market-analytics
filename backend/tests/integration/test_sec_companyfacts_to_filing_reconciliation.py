"""Synthetic PostgreSQL end-to-end Company Facts to filing-backed reconciliation."""
import hashlib
import json
import os
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.financial_data import FinancialFact
from app.models.identity import AssetIdentifier, IdentifierType, VerificationStatus
from app.services.business_quality.sec_xbrl_instance import XBRLInstanceResolution
from app.services.financial_data.sec_company_facts import SECCompanyFactsImportService
from app.services.financial_data.sec_persisted_filing_reconciliation import (
    SECPersistedFilingReconciliationService,
)
from app.services.financial_data.sec_xbrl_filing_persistence import (
    SECXBRLFilingPersistenceService,
)
from app.services.financial_data.sec_xbrl_reconciliation import FilingFactMatchStatus

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")

FACTS = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": "1000",
    "GrossProfit": "600",
    "OperatingIncomeLoss": "200",
    "NetIncomeLoss": "150",
    "NetCashProvidedByUsedInOperatingActivities": "180",
    "PaymentsToAcquirePropertyPlantAndEquipment": "50",
}


class SyntheticCompanyFactsClient:
    """SEC-shaped deterministic fixture; no request is sent to SEC."""

    COMPANY_FACTS_URL = "https://example.test/api/xbrl/companyfacts/CIK{cik}.json"

    async def company_facts(self, cik: str):
        us_gaap = {
            tag: {
                "units": {
                    "USD": [{
                        "val": value,
                        "start": "2024-01-01",
                        "end": "2024-12-31",
                        "filed": "2025-02-15",
                        "fy": 2024,
                        "fp": "FY",
                        "form": "10-K",
                        "accn": f"{cik}-25-000001",
                    }]
                }
            }
            for tag, value in FACTS.items()
        }
        payload = {"facts": {"us-gaap": us_gaap}}
        raw_text = json.dumps(payload, sort_keys=True)
        return payload, raw_text, hashlib.sha256(raw_text.encode()).hexdigest()


def _synthetic_xbrl(cik: str) -> bytes:
    facts = "\n".join(
        f'<us-gaap:{tag} contextRef="FY2024" unitRef="USD" decimals="0">{value}</us-gaap:{tag}>'
        for tag, value in FACTS.items()
    )
    return f'''<?xml version="1.0"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
 xmlns:us-gaap="http://fasb.org/us-gaap/2024"
 xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
 <xbrli:context id="FY2024">
  <xbrli:entity><xbrli:identifier scheme="https://www.sec.gov/CIK">{cik}</xbrli:identifier></xbrli:entity>
  <xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period>
 </xbrli:context>
 <xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
 {facts}
</xbrli:xbrl>'''.encode()


@pytest.mark.asyncio
async def test_synthetic_companyfacts_import_reconciles_to_persisted_filing_facts():
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id = uuid4()
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    accession = f"{cik}-25-000001"
    xml = _synthetic_xbrl(cik)
    resolution = XBRLInstanceResolution(
        cik=cik,
        accession_number=accession,
        filename="synthetic-instance.xml",
        url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/synthetic-instance.xml",
        index_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/index.json",
        content=xml,
        sha256=hashlib.sha256(xml).hexdigest(),
    )
    try:
        async with engine.begin() as connection:
            await connection.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Synthetic end-to-end SEC issuer', 'ACTIVE', now(), now())"
            ), {"id": company_id})

        async with factory() as session:
            imported = await SECCompanyFactsImportService(
                SyntheticCompanyFactsClient()
            ).import_company(session, company_id=company_id, cik=cik)
            assert imported["imported_facts"] == 6
            assert imported["normalized_facts"] == 6
            assert imported["skipped_observations"] == 0

            duplicate_company_id = uuid4()
            await session.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Second synthetic company for raw ownership check', 'ACTIVE', now(), now())"
            ), {"id": duplicate_company_id})
            with pytest.raises(ValueError, match="already associated with a different company"):
                await SECCompanyFactsImportService(
                    SyntheticCompanyFactsClient()
                ).import_company(session, company_id=duplicate_company_id, cik=cik)
            # Rejected raw-payload reuse rolls back the transaction opened by
            # the caller's company insert, leaving the session reusable.
            assert not session.in_transaction()

            session.add(AssetIdentifier(
                company_id=company_id,
                identifier_type=IdentifierType.CIK.value,
                value=cik,
                verification_status=VerificationStatus.VERIFIED.value,
                source_name="synthetic test fixture",
            ))
            await session.flush()

            persisted = await SECXBRLFilingPersistenceService().persist(
                session,
                company_id=company_id,
                resolution=resolution,
                filed_at=date(2025, 2, 15),
            )
            assert persisted.created is True
            assert persisted.context_count == 1
            assert persisted.unit_count == 1
            assert persisted.fact_count == 6

            source_facts = list((await session.scalars(
                select(FinancialFact).where(
                    FinancialFact.company_id == company_id,
                    FinancialFact.accession_number == accession,
                )
            )).all())
            assert len(source_facts) == 6

            reconciler = SECPersistedFilingReconciliationService()
            outcomes = [
                await reconciler.reconcile(session, financial_fact_id=fact.id)
                for fact in source_facts
            ]
            assert all(item.match.status == FilingFactMatchStatus.MATCH for item in outcomes)
            assert all(item.match.candidate_count == 1 for item in outcomes)
            assert all(item.match.matched_candidate is not None for item in outcomes)
            assert all(len(item.source_candidates) == 6 for item in outcomes)

            matched_concepts = {
                item.match.matched_candidate.concept_qname.rsplit("}", 1)[-1]
                for item in outcomes
                if item.match.matched_candidate is not None
            }
            assert matched_concepts == set(FACTS)
            await session.commit()
    finally:
        # Append-only rows intentionally remain only in the disposable CI database.
        await engine.dispose()
