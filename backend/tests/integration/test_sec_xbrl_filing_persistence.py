"""Synthetic PostgreSQL contract tests for immutable filing-backed XBRL records."""
import hashlib
import os
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.financial_data import (
    XBRLFilingContext,
    XBRLFilingDimension,
    XBRLFilingDocument,
    XBRLFilingFact,
    XBRLFilingUnit,
)
from app.models.identity import AssetIdentifier, IdentifierType, VerificationStatus

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


@pytest.mark.asyncio
async def test_xbrl_filing_persistence_is_immutable_and_document_scoped() -> None:
    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id = uuid4()
    document_id, other_document_id = uuid4(), uuid4()
    context_id, other_context_id, unit_id = uuid4(), uuid4(), uuid4()
    fact_id = uuid4()
    suffix = uuid4().hex
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    accession = f"{cik}-26-{suffix[:6]}"
    now = datetime.now(UTC)
    source = b"<synthetic-xbrl/>"
    digest = hashlib.sha256(source).hexdigest()

    def document(identifier, accession_number):
        return XBRLFilingDocument(
            id=identifier, company_id=company_id, cik=cik,
            accession_number=accession_number, filename="instance.xml",
            source_url="https://www.sec.gov/Archives/edgar/data/synthetic/instance.xml",
            index_url="https://www.sec.gov/Archives/edgar/data/synthetic/index.json",
            content_sha256=digest, content_bytes=source, byte_count=len(source),
            parser_version="test-parser-v1", retrieved_at=now,
        )

    try:
        async with factory() as session, session.begin():
            await session.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Synthetic XBRL issuer', 'ACTIVE', now(), now())"
            ), {"id": company_id})
            session.add_all([
                document(document_id, accession),
                document(other_document_id, f"{cik}-26-{suffix[6:12]}"),
            ])
            await session.flush()
            session.add_all([
                XBRLFilingContext(
                    id=context_id, filing_document_id=document_id, context_ref="c1",
                    entity_scheme="http://www.sec.gov/CIK", entity_identifier=cik,
                    period_kind="DURATION", start_date=date(2025, 1, 1),
                    end_date=date(2025, 12, 31),
                ),
                XBRLFilingContext(
                    id=other_context_id, filing_document_id=other_document_id, context_ref="c1",
                    entity_scheme="http://www.sec.gov/CIK", entity_identifier=cik,
                    period_kind="INSTANT", instant_date=date(2025, 12, 31),
                ),
                XBRLFilingUnit(
                    id=unit_id, filing_document_id=document_id, unit_ref="USD",
                    measures=["{http://www.xbrl.org/2003/iso4217}USD"],
                ),
            ])
            await session.flush()
            session.add(XBRLFilingDimension(
                context_id=context_id,
                axis_qname="{https://example.test/taxonomy}RegionAxis",
                member_qname="{https://example.test/taxonomy}NorthMember",
                dimension_kind="EXPLICIT", location="segment",
            ))
            session.add(XBRLFilingFact(
                id=fact_id, filing_document_id=document_id, fact_ordinal=0,
                concept_qname="{https://example.test/taxonomy}Revenue",
                context_id=context_id, unit_id=unit_id, value="123.45",
                decimals="-3", is_nil=False,
            ))
            await session.flush()

            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    session.add(XBRLFilingFact(
                        filing_document_id=document_id, fact_ordinal=1,
                        concept_qname="{https://example.test/taxonomy}Revenue",
                        context_id=other_context_id, value="123.45",
                    ))
                    await session.flush()

            with pytest.raises(DBAPIError):
                async with session.begin_nested():
                    await session.execute(
                        text("UPDATE xbrl_filing_facts SET value = '999' WHERE id = :id"),
                        {"id": fact_id},
                    )
            with pytest.raises(DBAPIError):
                async with session.begin_nested():
                    await session.execute(
                        text("DELETE FROM xbrl_filing_documents WHERE id = :id"),
                        {"id": document_id},
                    )

        async with engine.connect() as connection:
            fact_count = await connection.scalar(text(
                "SELECT count(*) FROM xbrl_filing_facts WHERE filing_document_id = :id"
            ), {"id": document_id})
            dimension_count = await connection.scalar(text(
                "SELECT count(*) FROM xbrl_filing_dimensions WHERE context_id = :id"
            ), {"id": context_id})
            preserved_value = await connection.scalar(text(
                "SELECT value FROM xbrl_filing_facts WHERE id = :id"
            ), {"id": fact_id})
            assert fact_count == 1
            assert dimension_count == 1
            assert preserved_value == "123.45"
    finally:
        # Append-only rows intentionally remain until the disposable CI database is dropped.
        await engine.dispose()


@pytest.mark.asyncio
async def test_transactional_service_persists_parser_output_idempotently() -> None:
    from dataclasses import replace

    from app.services.business_quality.sec_xbrl_instance import XBRLInstanceResolution
    from app.services.financial_data.sec_xbrl_filing_persistence import (
        SECXBRLFilingPersistenceService,
        XBRLFilingPersistenceConflict,
    )

    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id = uuid4()
    cik = "0000789019"
    accession = "0000789019-24-000020"
    xml = b"""<?xml version="1.0"?>
    <xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
      xmlns:us-gaap="http://fasb.org/us-gaap/2024"
      xmlns:iso4217="http://www.xbrl.org/2003/iso4217">
      <xbrli:context id="FY2024">
        <xbrli:entity><xbrli:identifier scheme="https://www.sec.gov/CIK">0000789019</xbrli:identifier>
          <xbrli:segment><xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">us-gaap:CloudMember</xbrldi:explicitMember></xbrli:segment>
        </xbrli:entity>
        <xbrli:period><xbrli:startDate>2023-07-01</xbrli:startDate><xbrli:endDate>2024-06-30</xbrli:endDate></xbrli:period>
      </xbrli:context>
      <xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>
      <us-gaap:Revenue contextRef="FY2024" unitRef="USD" decimals="-3">100</us-gaap:Revenue>
      <us-gaap:Revenue contextRef="FY2024" unitRef="USD" decimals="-3">100</us-gaap:Revenue>
    </xbrli:xbrl>"""
    digest = hashlib.sha256(xml).hexdigest()
    resolution = XBRLInstanceResolution(
        cik=cik,
        accession_number=accession,
        filename="msft-2024.xml",
        url="https://www.sec.gov/Archives/edgar/data/789019/000078901924000020/msft-2024.xml",
        index_url="https://www.sec.gov/Archives/edgar/data/789019/000078901924000020/index.json",
        content=xml,
        sha256=digest,
    )
    service = SECXBRLFilingPersistenceService()

    try:
        async with factory() as session, session.begin():
            await session.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Synthetic transactional issuer', 'ACTIVE', now(), now())"
            ), {"id": company_id})
            wrong_company_id = uuid4()
            overlap_company_id = uuid4()
            await session.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Wrong synthetic issuer', 'ACTIVE', now(), now())"
            ), {"id": wrong_company_id})
            await session.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'Overlapping CIK synthetic issuer', 'ACTIVE', now(), now())"
            ), {"id": overlap_company_id})
            session.add_all([
                AssetIdentifier(
                    company_id=company_id,
                    identifier_type=IdentifierType.CIK.value,
                    value=cik,
                    verification_status=VerificationStatus.VERIFIED.value,
                    source_name="synthetic test fixture",
                ),
                AssetIdentifier(
                    company_id=wrong_company_id,
                    identifier_type=IdentifierType.CIK.value,
                    value=cik,
                    verification_status=VerificationStatus.VERIFIED.value,
                    valid_from=date(2020, 1, 1),
                    valid_to=date(2024, 7, 31),
                    source_name="expired synthetic test fixture",
                ),
                AssetIdentifier(
                    company_id=overlap_company_id,
                    identifier_type=IdentifierType.CIK.value,
                    value=cik,
                    verification_status=VerificationStatus.VERIFIED.value,
                    valid_from=date(2019, 1, 1),
                    valid_to=date(2025, 1, 1),
                    source_name="overlap synthetic test fixture A",
                ),
                AssetIdentifier(
                    company_id=overlap_company_id,
                    identifier_type=IdentifierType.CIK.value,
                    value=cik,
                    verification_status=VerificationStatus.VERIFIED.value,
                    valid_from=date(2021, 1, 1),
                    valid_to=None,
                    source_name="overlap synthetic test fixture B",
                ),
            ])
            await session.flush()
            wrong_scheme_xml = xml.replace(
                b'scheme="https://www.sec.gov/CIK"',
                b'scheme="https://example.test/CIK"',
            )
            wrong_scheme_resolution = replace(
                resolution,
                content=wrong_scheme_xml,
                sha256=hashlib.sha256(wrong_scheme_xml).hexdigest(),
            )
            with pytest.raises(ValueError, match="unsupported SEC CIK entity scheme"):
                await service.persist(
                    session, company_id=company_id, resolution=wrong_scheme_resolution,
                    filed_at=date(2024, 8, 1),
                )
            with pytest.raises(ValueError, match="source URLs"):
                await service.persist(
                    session,
                    company_id=company_id,
                    resolution=replace(
                        resolution,
                        url="https://example.test/Archives/edgar/data/789019/000078901924000020/msft-2024.xml",
                    ),
                    filed_at=date(2024, 8, 1),
                )
            with pytest.raises(ValueError, match="source URLs"):
                await service.persist(
                    session,
                    company_id=company_id,
                    resolution=replace(
                        resolution,
                        index_url="https://example.test/Archives/edgar/data/789019/000078901924000020/index.json",
                    ),
                    filed_at=date(2024, 8, 1),
                )
            with pytest.raises(ValueError, match="verified.*CIK"):
                await service.persist(
                    session, company_id=wrong_company_id, resolution=resolution,
                    filed_at=date(2024, 8, 1),
                )
            with pytest.raises(ValueError, match="verified.*CIK"):
                await service.persist(
                    session, company_id=overlap_company_id, resolution=resolution,
                    filed_at=date(2024, 8, 1),
                )
            first = await service.persist(
                session, company_id=company_id, resolution=resolution,
                filed_at=date(2024, 8, 1),
            )
            second = await service.persist(
                session, company_id=company_id, resolution=resolution,
                filed_at=date(2024, 8, 1),
            )
            assert first.created is True
            assert first.context_count == 1
            assert first.dimension_count == 1
            assert first.unit_count == 1
            assert first.fact_count == 2
            assert second.created is False
            assert second.filing_document_id == first.filing_document_id

            changed_xml = xml.replace(b">100<", b">101<", 1)
            changed = replace(
                resolution,
                content=changed_xml,
                sha256=hashlib.sha256(changed_xml).hexdigest(),
            )
            with pytest.raises(XBRLFilingPersistenceConflict, match="immutable"):
                await service.persist(
                    session, company_id=company_id, resolution=changed,
                    filed_at=date(2024, 8, 1),
                )

        async with engine.connect() as connection:
            rows = await connection.execute(text(
                "SELECT fact_ordinal, value FROM xbrl_filing_facts "
                "WHERE filing_document_id = :id ORDER BY fact_ordinal"
            ), {"id": first.filing_document_id})
            assert rows.all() == [(0, "100"), (1, "100")]
    finally:
        await engine.dispose()



@pytest.mark.asyncio
async def test_filing_date_is_inclusive_for_cik_validity_boundaries() -> None:
    from app.services.business_quality.sec_xbrl_instance import XBRLInstanceResolution
    from app.services.financial_data.sec_xbrl_filing_persistence import (
        SECXBRLFilingPersistenceService,
    )

    engine = create_async_engine(DATABASE_URL)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    filing_date = date(2024, 8, 1)
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    accession_start = f"{cik}-24-000021"
    accession_end = f"{cik}-24-000022"
    start_company_id, end_company_id = uuid4(), uuid4()
    xml_template = b"""<?xml version="1.0"?>
    <xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance"
      xmlns:us-gaap="http://fasb.org/us-gaap/2024">
      <xbrli:context id="FY2024">
        <xbrli:entity><xbrli:identifier scheme="https://www.sec.gov/CIK">0000789019</xbrli:identifier></xbrli:entity>
        <xbrli:period><xbrli:startDate>2023-07-01</xbrli:startDate><xbrli:endDate>2024-06-30</xbrli:endDate></xbrli:period>
      </xbrli:context>
      <us-gaap:Revenue contextRef="FY2024" decimals="-3">100</us-gaap:Revenue>
    </xbrli:xbrl>"""
    xml = xml_template.replace(b"0000789019", cik.encode())
    digest = hashlib.sha256(xml).hexdigest()

    def resolution(accession_number: str) -> XBRLInstanceResolution:
        archive_url = (
            "https://www.sec.gov/Archives/edgar/data/"
            f"{int(cik)}/{accession_number.replace('-', '')}"
        )
        return XBRLInstanceResolution(
            cik=cik,
            accession_number=accession_number,
            filename="boundary-instance.xml",
            url=f"{archive_url}/boundary-instance.xml",
            index_url=f"{archive_url}/index.json",
            content=xml,
            sha256=digest,
        )

    service = SECXBRLFilingPersistenceService()
    try:
        async with factory() as session, session.begin():
            for company_id, name in (
                (start_company_id, "Inclusive valid_from issuer"),
                (end_company_id, "Inclusive valid_to issuer"),
            ):
                await session.execute(text(
                    "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                    "VALUES (:id, :name, 'ACTIVE', now(), now())"
                ), {"id": company_id, "name": name})
            session.add_all([
                AssetIdentifier(
                    company_id=start_company_id,
                    identifier_type=IdentifierType.CIK.value,
                    value=cik,
                    verification_status=VerificationStatus.VERIFIED.value,
                    valid_from=filing_date,
                    valid_to=None,
                    source_name="synthetic inclusive start boundary",
                ),
                AssetIdentifier(
                    company_id=end_company_id,
                    identifier_type=IdentifierType.CIK.value,
                    value=cik,
                    verification_status=VerificationStatus.VERIFIED.value,
                    valid_from=date(2024, 7, 1),
                    valid_to=filing_date,
                    source_name="synthetic inclusive end boundary",
                ),
            ])
            await session.flush()

            start_result = await service.persist(
                session,
                company_id=start_company_id,
                resolution=resolution(accession_start),
                filed_at=filing_date,
            )
            end_result = await service.persist(
                session,
                company_id=end_company_id,
                resolution=resolution(accession_end),
                filed_at=filing_date,
            )
            assert start_result.created is True
            assert end_result.created is True
    finally:
        await engine.dispose()
