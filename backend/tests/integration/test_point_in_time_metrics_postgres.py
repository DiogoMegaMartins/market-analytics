"""Verify point-in-time restatement selection through persisted metrics on disposable PostgreSQL."""
import hashlib
import json
import os
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.domain.fact_resolution import ResolutionPolicy
from app.models.financial_data import (
    FinancialMetricLineage,
    FinancialMetricResult,
    NormalizedFinancialFact,
)
from app.services.financial_data.sec_company_facts import SECCompanyFactsImportService
from app.services.metrics.persistence import FinancialMetricsService

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


class RestatedFixtureSECClient:
    """Synthetic SEC response containing an original filing and a later amendment."""

    COMPANY_FACTS_URL = "https://example.test/api/xbrl/companyfacts/CIK{cik}.json"

    async def company_facts(self, cik: str):
        accession = f"{cik}-25-000001"
        amended_accession = f"{cik}-25-000002"
        us_gaap = {
            "RevenueFromContractWithCustomerExcludingAssessedTax": {
                "units": {
                    "USD": [
                        {
                            "val": "1000",
                            "start": "2024-01-01",
                            "end": "2024-12-31",
                            "filed": "2025-02-15",
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "accn": accession,
                        },
                        {
                            "val": "1200",
                            "start": "2024-01-01",
                            "end": "2024-12-31",
                            "filed": "2025-03-05",
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K/A",
                            "accn": amended_accession,
                        },
                    ]
                }
            },
            "GrossProfit": {
                "units": {
                    "USD": [
                        {
                            "val": "600",
                            "start": "2024-01-01",
                            "end": "2024-12-31",
                            "filed": "2025-02-15",
                            "fy": 2024,
                            "fp": "FY",
                            "form": "10-K",
                            "accn": accession,
                        }
                    ]
                }
            },
        }
        payload = {"facts": {"us-gaap": us_gaap}}
        raw_text = json.dumps(payload, sort_keys=True)
        return payload, raw_text, hashlib.sha256(raw_text.encode("utf-8")).hexdigest()


@pytest.mark.asyncio
async def test_point_in_time_restatement_flows_into_persisted_metrics_and_lineage():
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id = uuid4()
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                    "VALUES (:id, 'Point-in-time restatement fixture', 'ACTIVE', now(), now())"
                ),
                {"id": company_id},
            )

        async with factory() as session:
            imported = await SECCompanyFactsImportService(
                RestatedFixtureSECClient()
            ).import_company(session, company_id=company_id, cik=cik)
            assert imported["imported_facts"] == 3
            assert imported["normalized_facts"] == 3
            assert imported["skipped_observations"] == 0

        service = FinancialMetricsService()
        scenarios = (
            (
                ResolutionPolicy.AS_KNOWN_AT,
                __import__("datetime").date(2025, 2, 20),
                Decimal("0.6"),
                Decimal("1000"),
            ),
            (
                ResolutionPolicy.AS_KNOWN_AT,
                __import__("datetime").date(2025, 3, 10),
                Decimal("0.5"),
                Decimal("1200"),
            ),
            (ResolutionPolicy.LATEST_RESTATED, None, Decimal("0.5"), Decimal("1200")),
        )

        for policy, cutoff, expected_margin, expected_revenue in scenarios:
            async with factory() as session:
                result = await service.calculate_annual(
                    session,
                    company_id=company_id,
                    fiscal_year=2024,
                    policy=policy,
                    as_known_at=cutoff,
                )
                await session.commit()

            assert result["status"] == "COMPLETED"
            assert result["resolution_policy"] == policy.value
            margin = next(
                item for item in result["metrics"]
                if item["metric_id"] == "FIN.GROSS_MARGIN"
            )
            assert margin["status"] == "CALCULATED"
            assert Decimal(margin["value"]) == expected_margin

            async with factory() as session:
                persisted_margin = await session.scalar(
                    select(FinancialMetricResult).where(
                        FinancialMetricResult.run_id == result["run_id"],
                        FinancialMetricResult.metric_id == "FIN.GROSS_MARGIN",
                    )
                )
                assert persisted_margin is not None
                lineage_rows = list(
                    (
                        await session.scalars(
                            select(NormalizedFinancialFact)
                            .join(
                                FinancialMetricLineage,
                                FinancialMetricLineage.normalized_fact_id
                                == NormalizedFinancialFact.id,
                            )
                            .where(FinancialMetricLineage.result_id == persisted_margin.id)
                        )
                    ).all()
                )
                assert {row.metric_id for row in lineage_rows} == {
                    "FIN.REVENUE",
                    "FIN.GROSS_PROFIT",
                }
                selected_revenue = next(
                    row for row in lineage_rows if row.metric_id == "FIN.REVENUE"
                )
                assert selected_revenue.value == expected_revenue
                assert selected_revenue.filed_at is not None
                assert selected_revenue.source_fact_id is not None
    finally:
        # Immutable source facts are retained only in this disposable CI database.
        await engine.dispose()
