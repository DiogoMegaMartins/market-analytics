"""Synthetic PostgreSQL tests for read-only persisted SEC filing reconciliation."""
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.financial_data import (
    FinancialFact,
    SECRawCompanyFacts,
    XBRLFilingContext,
    XBRLFilingDimension,
    XBRLFilingDocument,
    XBRLFilingFact,
    XBRLFilingUnit,
)
from app.services.financial_data.sec_persisted_filing_reconciliation import (
    SECPersistedFilingReconciliationService,
)
from app.services.financial_data.sec_xbrl_reconciliation import FilingFactMatchStatus

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


@pytest.mark.asyncio
async def test_reconciles_persisted_facts_and_preserves_dimensional_ambiguity() -> None:
    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id, raw_id, financial_id = uuid4(), uuid4(), uuid4()
    document_id, context_id, unit_id, filing_fact_id = (uuid4() for _ in range(4))
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    accession = f"{cik}-26-{uuid4().int % 1_000_000:06d}"
    now = datetime.now(UTC)
    service = SECPersistedFilingReconciliationService()

    try:
        async with factory() as session, session.begin():
            await session.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Synthetic reconciliation issuer', 'ACTIVE', now(), now())"
            ), {"id": company_id})
            session.add(SECRawCompanyFacts(
                id=raw_id, company_id=company_id, cik=cik, provider="SEC",
                source_url="https://data.sec.gov/api/xbrl/companyfacts/CIK0000789019.json",
                payload_hash="a" * 64, payload_text="{}", retrieved_at=now,
                connector_version="test-v1",
            ))
            await session.flush()
            session.add(FinancialFact(
                id=financial_id, company_id=company_id, raw_record_id=raw_id,
                cik=cik, external_fact_key="b" * 64, metric_id="FIN.REVENUE",
                taxonomy="us-gaap", tag="RevenueFromContractWithCustomerExcludingAssessedTax",
                value=Decimal(100), unit="USD", currency="USD",
                period_kind="DURATION", start_date=date(2023, 7, 1),
                end_date=date(2024, 6, 30), fiscal_year=2024, fiscal_period="FY",
                form="10-K", accession_number=accession, filed_at=date(2024, 8, 1),
                retrieved_at=now, mapping_version="test-v1",
            ))
            session.add(XBRLFilingDocument(
                id=document_id, company_id=company_id, cik=cik,
                accession_number=accession, filename="instance.xml",
                source_url="https://www.sec.gov/Archives/edgar/data/789019/instance.xml",
                index_url="https://www.sec.gov/Archives/edgar/data/789019/index.json",
                content_sha256="c" * 64, content_bytes=b"<xbrl/>", byte_count=7,
                filed_at=date(2024, 8, 1), parser_version="test-v1",
                retrieved_at=now,
            ))
            await session.flush()
            session.add_all([
                XBRLFilingContext(
                    id=context_id, filing_document_id=document_id, context_ref="FY2024",
                    entity_scheme="https://www.sec.gov/CIK", entity_identifier=cik,
                    period_kind="DURATION", start_date=date(2023, 7, 1),
                    end_date=date(2024, 6, 30),
                ),
                XBRLFilingUnit(
                    id=unit_id, filing_document_id=document_id, unit_ref="USD",
                    measures=["{http://www.xbrl.org/2003/iso4217}USD"],
                    numerator=[], denominator=[],
                ),
            ])
            await session.flush()
            session.add(XBRLFilingFact(
                id=filing_fact_id, filing_document_id=document_id, fact_ordinal=0,
                concept_qname=(
                    "{http://fasb.org/us-gaap/2024}"
                    "RevenueFromContractWithCustomerExcludingAssessedTax"
                ),
                context_id=context_id, unit_id=unit_id, value="100",
                decimals="-3", is_nil=False,
            ))
            await session.flush()

            # A matching filing occurrence must still be rejected when its XBRL
            # context identifies a different entity than the filing's CIK.
            wrong_entity_context_id, wrong_entity_fact_id = uuid4(), uuid4()
            wrong_entity_cik = "0000000001" if cik != "0000000001" else "0000000002"
            session.add(XBRLFilingContext(
                id=wrong_entity_context_id, filing_document_id=document_id,
                context_ref="FY2024-WRONG-ENTITY",
                entity_scheme="https://www.sec.gov/CIK",
                entity_identifier=wrong_entity_cik, period_kind="DURATION",
                start_date=date(2023, 7, 1), end_date=date(2024, 6, 30),
            ))
            await session.flush()
            session.add(XBRLFilingFact(
                id=wrong_entity_fact_id, filing_document_id=document_id,
                fact_ordinal=5,
                concept_qname=(
                    "{http://fasb.org/us-gaap/2024}"
                    "RevenueFromContractWithCustomerExcludingAssessedTax"
                ),
                context_id=wrong_entity_context_id, unit_id=unit_id,
                value="100", decimals="-3", is_nil=False,
            ))
            await session.flush()

            # A matching numeric identifier under an unrelated scheme is not an
            # SEC CIK identity and must not enter the eligible candidate set.
            wrong_scheme_context_id, wrong_scheme_fact_id = uuid4(), uuid4()
            session.add(XBRLFilingContext(
                id=wrong_scheme_context_id, filing_document_id=document_id,
                context_ref="FY2024-WRONG-SCHEME",
                entity_scheme="https://example.test/issuer-id",
                entity_identifier=cik, period_kind="DURATION",
                start_date=date(2023, 7, 1), end_date=date(2024, 6, 30),
            ))
            await session.flush()
            session.add(XBRLFilingFact(
                id=wrong_scheme_fact_id, filing_document_id=document_id,
                fact_ordinal=7,
                concept_qname=(
                    "{http://fasb.org/us-gaap/2024}"
                    "RevenueFromContractWithCustomerExcludingAssessedTax"
                ),
                context_id=wrong_scheme_context_id, unit_id=unit_id,
                value="100", decimals="-3", is_nil=False,
            ))
            await session.flush()

            matched = await service.reconcile(session, financial_fact_id=financial_id)
            assert matched.match.status == FilingFactMatchStatus.MATCH
            assert matched.match.candidate_count == 1
            assert matched.match.matched_candidate is not None
            assert len(matched.source_candidates) == 3
            assert any(
                reference.filing_fact_id == wrong_scheme_fact_id
                and reference.context_id == wrong_scheme_context_id
                for reference in matched.source_candidates
            )
            assert matched.source_candidates[0].filing_fact_id == filing_fact_id
            assert any(
                reference.filing_fact_id == filing_fact_id
                and reference.context_id == context_id
                for reference in matched.source_candidates
            )

            # Cash flow and CAPEX must reconcile through the persisted filing path too,
            # not only through the pure unit-level matcher.
            additional_facts = [
                (
                    uuid4(), uuid4(), 1, "FIN.OCF",
                    "NetCashProvidedByUsedInOperatingActivities", Decimal(180),
                ),
                (
                    uuid4(), uuid4(), 2, "FIN.CAPEX",
                    "PaymentsToAcquirePropertyPlantAndEquipment", Decimal(50),
                ),
            ]
            for source_id, filing_id, ordinal, metric_id, tag, value in additional_facts:
                session.add(FinancialFact(
                    id=source_id, company_id=company_id, raw_record_id=raw_id,
                    cik=cik, external_fact_key=uuid4().hex.ljust(64, "0"),
                    metric_id=metric_id, taxonomy="us-gaap", tag=tag,
                    value=value, unit="USD", currency="USD",
                    period_kind="DURATION", start_date=date(2023, 7, 1),
                    end_date=date(2024, 6, 30), fiscal_year=2024,
                    fiscal_period="FY", form="10-K", accession_number=accession,
                    filed_at=date(2024, 8, 1), retrieved_at=now,
                    mapping_version="test-v1",
                ))
                session.add(XBRLFilingFact(
                    id=filing_id, filing_document_id=document_id,
                    fact_ordinal=ordinal,
                    concept_qname=f"{{http://fasb.org/us-gaap/2024}}{tag}",
                    context_id=context_id, unit_id=unit_id,
                    value=str(value), decimals="-3", is_nil=False,
                ))
            await session.flush()

            for source_id, filing_id, _, metric_id, _, _ in additional_facts:
                persisted_match = await service.reconcile(
                    session, financial_fact_id=source_id
                )
                assert persisted_match.match.status == FilingFactMatchStatus.MATCH
                assert persisted_match.match.candidate_count == 1
                assert persisted_match.match.matched_candidate is not None
                assert any(
                    reference.filing_fact_id == filing_id
                    for reference in persisted_match.source_candidates
                )
                assert metric_id in {"FIN.OCF", "FIN.CAPEX"}

            # A persisted nil occurrence with the right concept, context and unit
            # must not be treated as a numeric match for Company Facts.
            nil_source_id, nil_filing_fact_id = uuid4(), uuid4()
            session.add(FinancialFact(
                id=nil_source_id, company_id=company_id, raw_record_id=raw_id,
                cik=cik, external_fact_key=uuid4().hex.ljust(64, "0"),
                metric_id="FIN.NET_INCOME", taxonomy="us-gaap", tag="NetIncomeLoss",
                value=Decimal(15), unit="USD", currency="USD",
                period_kind="DURATION", start_date=date(2023, 7, 1),
                end_date=date(2024, 6, 30), fiscal_year=2024, fiscal_period="FY",
                form="10-K", accession_number=accession, filed_at=date(2024, 8, 1),
                retrieved_at=now, mapping_version="test-v1",
            ))
            await session.flush()
            session.add(XBRLFilingFact(
                id=nil_filing_fact_id, filing_document_id=document_id,
                fact_ordinal=6,
                concept_qname="{http://fasb.org/us-gaap/2024}NetIncomeLoss",
                context_id=context_id, unit_id=unit_id,
                value=None, decimals="-3", is_nil=True,
            ))
            await session.flush()
            nil_match = await service.reconcile(session, financial_fact_id=nil_source_id)
            assert nil_match.match.status == FilingFactMatchStatus.NO_MATCH
            assert nil_match.match.candidate_count == 0
            assert nil_match.match.reason == "NO_EXACT_FILING_FACT"
            assert any(
                reference.filing_fact_id == nil_filing_fact_id
                for reference in nil_match.source_candidates
            )

            # Persisted candidates with the right concept/value but wrong unit
            # or reporting period must not reconcile.
            eur_unit_id, prior_context_id = uuid4(), uuid4()
            wrong_unit_source_id, wrong_period_source_id = uuid4(), uuid4()
            wrong_unit_filing_id, wrong_period_filing_id = uuid4(), uuid4()
            session.add_all([
                FinancialFact(
                    id=wrong_unit_source_id, company_id=company_id, raw_record_id=raw_id,
                    cik=cik, external_fact_key=uuid4().hex.ljust(64, "0"),
                    metric_id="FIN.GROSS_PROFIT", taxonomy="us-gaap", tag="GrossProfit",
                    value=Decimal(60), unit="USD", currency="USD",
                    period_kind="DURATION", start_date=date(2023, 7, 1),
                    end_date=date(2024, 6, 30), fiscal_year=2024, fiscal_period="FY",
                    form="10-K", accession_number=accession, filed_at=date(2024, 8, 1),
                    retrieved_at=now, mapping_version="test-v1",
                ),
                FinancialFact(
                    id=wrong_period_source_id, company_id=company_id, raw_record_id=raw_id,
                    cik=cik, external_fact_key=uuid4().hex.ljust(64, "0"),
                    metric_id="FIN.OPERATING_INCOME", taxonomy="us-gaap",
                    tag="OperatingIncomeLoss", value=Decimal(20), unit="USD",
                    currency="USD", period_kind="DURATION",
                    start_date=date(2023, 7, 1), end_date=date(2024, 6, 30),
                    fiscal_year=2024, fiscal_period="FY", form="10-K",
                    accession_number=accession, filed_at=date(2024, 8, 1),
                    retrieved_at=now, mapping_version="test-v1",
                ),
            ])
            await session.flush()
            session.add_all([
                XBRLFilingUnit(
                    id=eur_unit_id, filing_document_id=document_id, unit_ref="EUR",
                    measures=["{http://www.xbrl.org/2003/iso4217}EUR"],
                    numerator=[], denominator=[],
                ),
                XBRLFilingContext(
                    id=prior_context_id, filing_document_id=document_id,
                    context_ref="FY2023", entity_scheme="https://www.sec.gov/CIK",
                    entity_identifier=cik, period_kind="DURATION",
                    start_date=date(2022, 7, 1), end_date=date(2023, 6, 30),
                ),
            ])
            await session.flush()
            session.add_all([
                XBRLFilingFact(
                    id=wrong_unit_filing_id, filing_document_id=document_id,
                    fact_ordinal=3,
                    concept_qname="{http://fasb.org/us-gaap/2024}GrossProfit",
                    context_id=context_id, unit_id=eur_unit_id,
                    value="60", decimals="-3", is_nil=False,
                ),
                XBRLFilingFact(
                    id=wrong_period_filing_id, filing_document_id=document_id,
                    fact_ordinal=4,
                    concept_qname="{http://fasb.org/us-gaap/2024}OperatingIncomeLoss",
                    context_id=prior_context_id, unit_id=unit_id,
                    value="20", decimals="-3", is_nil=False,
                ),
            ])
            await session.flush()

            wrong_unit_match = await service.reconcile(
                session, financial_fact_id=wrong_unit_source_id
            )
            assert wrong_unit_match.match.status == FilingFactMatchStatus.NO_MATCH
            assert wrong_unit_match.match.candidate_count == 0

            wrong_period_match = await service.reconcile(
                session, financial_fact_id=wrong_period_source_id
            )
            assert wrong_period_match.match.status == FilingFactMatchStatus.NO_MATCH
            assert wrong_period_match.match.candidate_count == 0

            session.add_all([
                XBRLFilingDimension(
                    context_id=context_id,
                    axis_qname="{https://example.test/taxonomy}RegionAxis",
                    member_qname="{https://example.test/taxonomy}NorthMember",
                    dimension_kind="EXPLICIT", location="segment",
                ),
                XBRLFilingDimension(
                    context_id=context_id,
                    axis_qname="{https://example.test/taxonomy}ProductAxis",
                    member_qname=None,
                    dimension_kind="TYPED", location="scenario",
                    typed_value_xml="<Product>Cloud</Product>",
                ),
            ])
            await session.flush()
            ambiguous = await service.reconcile(session, financial_fact_id=financial_id)
            assert ambiguous.match.status == FilingFactMatchStatus.AMBIGUOUS
            assert ambiguous.match.reason == "DIMENSIONAL_SCOPE_UNRESOLVED"
            assert ambiguous.match.candidate_count == 1
            assert len(ambiguous.source_candidates) == 8

            for source_id, _, _, metric_id, _, _ in additional_facts:
                cash_flow_ambiguous = await service.reconcile(
                    session, financial_fact_id=source_id
                )
                assert cash_flow_ambiguous.match.status == FilingFactMatchStatus.AMBIGUOUS
                assert cash_flow_ambiguous.match.reason == "DIMENSIONAL_SCOPE_UNRESOLVED"
                assert cash_flow_ambiguous.match.candidate_count == 1
                assert metric_id in {"FIN.OCF", "FIN.CAPEX"}
    finally:
        await engine.dispose()



@pytest.mark.asyncio
async def test_reconciliation_rejects_financial_fact_linked_to_another_company_raw_payload() -> None:
    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id, raw_owner_id, raw_id, financial_id = (
        uuid4(), uuid4(), uuid4(), uuid4()
    )
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    now = datetime.now(UTC)
    try:
        async with factory() as session, session.begin():
            for identifier, name in (
                (company_id, "Financial fact synthetic owner"),
                (raw_owner_id, "Raw payload synthetic owner"),
            ):
                await session.execute(text(
                    "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                    "VALUES (:id, :name, 'ACTIVE', now(), now())"
                ), {"id": identifier, "name": name})
            session.add(SECRawCompanyFacts(
                id=raw_id, company_id=raw_owner_id, cik=cik, provider="SEC",
                source_url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                payload_hash="d" * 64, payload_text="{}", retrieved_at=now,
                connector_version="test-v1",
            ))
            await session.flush()
            session.add(FinancialFact(
                id=financial_id, company_id=company_id, raw_record_id=raw_id,
                cik=cik, external_fact_key=uuid4().hex.ljust(64, "0"),
                metric_id="FIN.REVENUE", taxonomy="us-gaap", tag="Revenues",
                value=Decimal(100), unit="USD", currency="USD",
                period_kind="DURATION", start_date=date(2025, 1, 1),
                end_date=date(2025, 12, 31), fiscal_year=2025, fiscal_period="FY",
                form="10-K", accession_number=f"{cik}-26-000001",
                filed_at=date(2026, 2, 1), retrieved_at=now, mapping_version="test-v1",
            ))
            await session.flush()

            result = await SECPersistedFilingReconciliationService().reconcile(
                session, financial_fact_id=financial_id
            )
            assert result.match.status == FilingFactMatchStatus.NO_MATCH
            assert result.match.candidate_count == 0
            assert result.match.reason == "RAW_SOURCE_IDENTITY_MISMATCH"
            assert result.source_candidates == ()
    finally:
        await engine.dispose()
