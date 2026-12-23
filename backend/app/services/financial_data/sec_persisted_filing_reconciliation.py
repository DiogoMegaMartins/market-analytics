"""Read-only reconciliation of persisted Company Facts against filing XBRL records."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financial_data import (
    FinancialFact,
    SECRawCompanyFacts,
    XBRLFilingContext,
    XBRLFilingDimension,
    XBRLFilingDocument,
    XBRLFilingFact,
    XBRLFilingUnit,
)
from app.services.financial_data.sec_xbrl_reconciliation import (
    CompanyFactsObservation,
    FilingFactCandidate,
    FilingFactMatchResult,
    FilingFactMatchStatus,
    match_company_facts_observation,
)


@dataclass(frozen=True)
class PersistedFilingFactReference:
    """Database identity for a source occurrence; never changes the pure matcher DTO."""

    filing_document_id: UUID
    filing_fact_id: UUID
    context_id: UUID
    fact_ordinal: int


@dataclass(frozen=True)
class PersistedFilingReconciliationResult:
    financial_fact_id: UUID
    match: FilingFactMatchResult
    source_candidates: tuple[PersistedFilingFactReference, ...]


SEC_CIK_ENTITY_SCHEMES = frozenset(
    {
        "http://www.sec.gov/CIK",
        "https://www.sec.gov/CIK",
    }
)


class SECPersistedFilingReconciliationService:
    """Build candidates from immutable persisted rows and run the strict pure matcher."""

    async def reconcile(
        self, session: AsyncSession, *, financial_fact_id: UUID
    ) -> PersistedFilingReconciliationResult:
        financial_fact = await session.get(FinancialFact, financial_fact_id)
        if financial_fact is None:
            raise LookupError("Financial fact does not exist")
        if not financial_fact.accession_number:
            return PersistedFilingReconciliationResult(
                financial_fact_id=financial_fact.id,
                match=FilingFactMatchResult(
                    status=FilingFactMatchStatus.NO_MATCH,
                    candidate_count=0,
                    reason="MISSING_ACCESSION",
                ),
                source_candidates=(),
            )

        raw_record = await session.get(SECRawCompanyFacts, financial_fact.raw_record_id)
        if (
            raw_record is None
            or raw_record.company_id != financial_fact.company_id
            or raw_record.cik != financial_fact.cik
            or raw_record.provider != "SEC"
        ):
            return PersistedFilingReconciliationResult(
                financial_fact_id=financial_fact.id,
                match=FilingFactMatchResult(
                    status=FilingFactMatchStatus.NO_MATCH,
                    candidate_count=0,
                    reason="RAW_SOURCE_IDENTITY_MISMATCH",
                ),
                source_candidates=(),
            )

        has_dimensions = exists(
            select(1).where(XBRLFilingDimension.context_id == XBRLFilingContext.id)
        )
        statement = (
            select(
                XBRLFilingFact,
                XBRLFilingContext,
                XBRLFilingUnit,
                XBRLFilingDocument,
                has_dimensions.label("has_dimensions"),
            )
            .join(
                XBRLFilingContext,
                XBRLFilingContext.id == XBRLFilingFact.context_id,
            )
            .join(
                XBRLFilingDocument,
                XBRLFilingDocument.id == XBRLFilingFact.filing_document_id,
            )
            .outerjoin(
                XBRLFilingUnit,
                XBRLFilingUnit.id == XBRLFilingFact.unit_id,
            )
            .where(
                XBRLFilingDocument.company_id == financial_fact.company_id,
                XBRLFilingDocument.cik == financial_fact.cik,
                XBRLFilingDocument.accession_number == financial_fact.accession_number,
            )
            .order_by(XBRLFilingFact.fact_ordinal)
        )
        rows = (await session.execute(statement)).all()

        candidates: list[FilingFactCandidate] = []
        references: list[PersistedFilingFactReference] = []
        for fact, context, unit, document, dimensioned in rows:
            candidates.append(
                FilingFactCandidate(
                    # A numeric identifier is not enough: the context must explicitly
                    # identify the SEC CIK namespace before it can match Company Facts.
                    cik=(
                        context.entity_identifier
                        if context.entity_scheme in SEC_CIK_ENTITY_SCHEMES
                        else ""
                    ),
                    accession_number=document.accession_number,
                    concept_qname=fact.concept_qname,
                    unit_measures=tuple(unit.measures) if unit is not None else (),
                    unit_numerator=tuple(unit.numerator) if unit is not None else (),
                    unit_denominator=tuple(unit.denominator) if unit is not None else (),
                    value=fact.value,
                    decimals=fact.decimals,
                    is_nil=fact.is_nil,
                    start_date=context.start_date,
                    end_date=context.end_date,
                    instant_date=context.instant_date,
                    has_dimensions=bool(dimensioned),
                )
            )
            references.append(
                PersistedFilingFactReference(
                    filing_document_id=document.id,
                    filing_fact_id=fact.id,
                    context_id=context.id,
                    fact_ordinal=fact.fact_ordinal,
                )
            )

        observation = CompanyFactsObservation(
            cik=financial_fact.cik,
            accession_number=financial_fact.accession_number,
            tag=financial_fact.tag,
            unit=financial_fact.unit,
            value=financial_fact.value,
            start_date=financial_fact.start_date,
            end_date=financial_fact.end_date,
            decimals=None,
        )
        match = match_company_facts_observation(observation, candidates)
        return PersistedFilingReconciliationResult(
            financial_fact_id=financial_fact.id,
            match=match,
            source_candidates=tuple(references),
        )
