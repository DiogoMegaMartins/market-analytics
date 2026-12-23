"""Transactional, append-only persistence for resolved SEC XBRL filing instances."""
from __future__ import annotations  # noqa: I001

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.identity import AssetIdentifier, IdentifierType, VerificationStatus
from app.models.financial_data import (
    XBRLFilingContext,
    XBRLFilingDimension,
    XBRLFilingDocument,
    XBRLFilingFact,
    XBRLFilingUnit,
)
from app.providers.sec.xbrl_instance import parse_xbrl_instance
from app.services.business_quality.sec_xbrl_instance import XBRLInstanceResolution


PARSER_VERSION = "sec-xbrl-instance-v1"
_ACCESSION_PATTERN = re.compile(r"^\d{10}-\d{2}-\d{6}$")


class XBRLFilingPersistenceConflict(ValueError):
    """An accession already exists with different immutable source or ownership."""


@dataclass(frozen=True)
class XBRLFilingPersistenceResult:
    filing_document_id: UUID
    created: bool
    context_count: int
    dimension_count: int
    unit_count: int
    fact_count: int


class SECXBRLFilingPersistenceService:
    """Persist one resolved filing atomically without committing the caller's transaction.

    The caller owns the outer transaction. A nested transaction makes this operation
    all-or-nothing even when it is composed into a larger unit of work.
    """

    async def persist(
        self,
        session: AsyncSession,
        *,
        company_id: UUID,
        resolution: XBRLInstanceResolution,
        filed_at: date | None = None,
        retrieved_at: datetime | None = None,
        parser_version: str = PARSER_VERSION,
    ) -> XBRLFilingPersistenceResult:
        from app.providers.sec.client import SECClient

        cik = SECClient.normalize_cik(resolution.cik)
        if not _ACCESSION_PATTERN.fullmatch(resolution.accession_number):
            raise ValueError("Invalid SEC accession number")
        if resolution.accession_number[:10] != cik:
            raise ValueError("SEC accession CIK does not match the resolved filing CIK")
        if filed_at is None:
            raise ValueError("Filing date is required to verify the company's CIK mapping")
        verified_cik_ids = (
            await session.scalars(
                select(AssetIdentifier.id).where(
                    AssetIdentifier.company_id == company_id,
                    AssetIdentifier.identifier_type == IdentifierType.CIK.value,
                    AssetIdentifier.value == cik,
                    AssetIdentifier.verification_status == VerificationStatus.VERIFIED.value,
                    or_(AssetIdentifier.valid_from.is_(None), AssetIdentifier.valid_from <= filed_at),
                    or_(AssetIdentifier.valid_to.is_(None), AssetIdentifier.valid_to >= filed_at),
                )
            )
        ).all()
        if len(verified_cik_ids) != 1:
            raise ValueError(
                "Company must have exactly one verified, filing-date-valid CIK identifier "
                "matching the XBRL filing"
            )
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.xml", resolution.filename, re.IGNORECASE)
            or ".." in resolution.filename
        ):
            raise ValueError("Invalid XBRL instance filename")
        accession_path = resolution.accession_number.replace("-", "")
        filing_archive_url = (
            "https://www.sec.gov/Archives/edgar/data/"
            f"{int(cik)}/{accession_path}"
        )
        expected_source_url = f"{filing_archive_url}/{resolution.filename}"
        expected_index_url = f"{filing_archive_url}/index.json"
        if resolution.url != expected_source_url or resolution.index_url != expected_index_url:
            raise ValueError("XBRL source URLs do not match the SEC filing CIK and accession")
        digest = sha256(resolution.content).hexdigest()
        if digest != resolution.sha256:
            raise ValueError("Resolved XBRL content SHA-256 does not match its bytes")
        parsed = parse_xbrl_instance(resolution.content)

        # SEC filing contexts should identify the issuer CIK. Do not silently persist
        # a document whose SEC entity identifiers disagree with the accession CIK.
        for context in parsed.contexts:
            if context.entity_scheme not in {
                "http://www.sec.gov/CIK",
                "https://www.sec.gov/CIK",
            }:
                raise ValueError(
                    f"XBRL context {context.context_id!r} uses an unsupported SEC CIK entity scheme"
                )
            if SECClient.normalize_cik(context.entity_identifier) != cik:
                raise ValueError(
                    f"XBRL context {context.context_id!r} entity CIK does not match filing CIK"
                )

        now = retrieved_at or datetime.now(UTC)
        async with session.begin_nested():
            insert_document = pg_insert(XBRLFilingDocument).values(
                company_id=company_id,
                cik=cik,
                accession_number=resolution.accession_number,
                filename=resolution.filename,
                source_url=resolution.url,
                index_url=resolution.index_url,
                content_sha256=digest,
                content_bytes=resolution.content,
                byte_count=len(resolution.content),
                filed_at=filed_at,
                parser_version=parser_version,
                retrieved_at=now,
            ).on_conflict_do_nothing(
                index_elements=["cik", "accession_number"],
            ).returning(XBRLFilingDocument.id)
            document_id = (await session.execute(insert_document)).scalar_one_or_none()

            if document_id is None:
                existing = await session.scalar(
                    select(XBRLFilingDocument)
                    .where(
                        XBRLFilingDocument.cik == cik,
                        XBRLFilingDocument.accession_number == resolution.accession_number,
                    )
                    .with_for_update()
                )
                if existing is None:
                    raise RuntimeError("Accession conflict occurred but existing filing was not found")
                immutable_match = (
                    existing.company_id == company_id
                    and existing.content_sha256 == digest
                    and existing.filename == resolution.filename
                    and existing.source_url == resolution.url
                    and existing.index_url == resolution.index_url
                    and existing.parser_version == parser_version
                    and existing.filed_at == filed_at
                )
                if not immutable_match:
                    raise XBRLFilingPersistenceConflict(
                        "Accession already exists with different source bytes, provenance, parser "
                        "version or company mapping; immutable filing was not changed"
                    )
                return XBRLFilingPersistenceResult(
                    filing_document_id=existing.id,
                    created=False,
                    context_count=0,
                    dimension_count=0,
                    unit_count=0,
                    fact_count=0,
                )

            context_ids: dict[str, UUID] = {}
            context_rows: list[XBRLFilingContext] = []
            dimension_rows: list[XBRLFilingDimension] = []
            for context in parsed.contexts:
                context_id = uuid4()
                context_ids[context.context_id] = context_id
                period = context.period
                if period.instant is not None:
                    period_kind = "INSTANT"
                    start_date = None
                    end_date = None
                    instant_date = period.instant
                else:
                    period_kind = "DURATION"
                    start_date = period.start
                    end_date = period.end
                    instant_date = None
                context_rows.append(XBRLFilingContext(
                    id=context_id,
                    filing_document_id=document_id,
                    context_ref=context.context_id,
                    entity_scheme=context.entity_scheme,
                    entity_identifier=context.entity_identifier,
                    period_kind=period_kind,
                    start_date=start_date,
                    end_date=end_date,
                    instant_date=instant_date,
                ))
                for dimension in context.dimensions:
                    is_typed = dimension.kind == "TYPED"
                    dimension_rows.append(XBRLFilingDimension(
                        context_id=context_id,
                        axis_qname=dimension.axis,
                        member_qname=None if is_typed else dimension.member,
                        dimension_kind=dimension.kind,
                        location=dimension.location,
                        typed_value_xml=dimension.member if is_typed else None,
                    ))

            unit_ids: dict[str, UUID] = {}
            unit_rows: list[XBRLFilingUnit] = []
            for unit in parsed.units:
                unit_id = uuid4()
                unit_ids[unit.unit_id] = unit_id
                unit_rows.append(XBRLFilingUnit(
                    id=unit_id,
                    filing_document_id=document_id,
                    unit_ref=unit.unit_id,
                    measures=list(unit.measures),
                    numerator=list(unit.numerator),
                    denominator=list(unit.denominator),
                ))

            fact_rows = [
                XBRLFilingFact(
                    filing_document_id=document_id,
                    fact_ordinal=ordinal,
                    concept_qname=fact.concept,
                    context_id=context_ids[fact.context_id],
                    unit_id=unit_ids.get(fact.unit_id) if fact.unit_id is not None else None,
                    value=fact.value,
                    decimals=fact.decimals,
                    precision=fact.precision,
                    is_nil=fact.is_nil,
                )
                for ordinal, fact in enumerate(parsed.facts)
            ]

            session.add_all(context_rows)
            await session.flush()
            session.add_all(unit_rows)
            await session.flush()
            session.add_all(dimension_rows)
            session.add_all(fact_rows)
            await session.flush()

        return XBRLFilingPersistenceResult(
            filing_document_id=document_id,
            created=True,
            context_count=len(context_rows),
            dimension_count=len(dimension_rows),
            unit_count=len(unit_rows),
            fact_count=len(fact_rows),
        )
