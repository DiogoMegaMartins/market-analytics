"""End-to-end SEC ingestion to persisted annual metrics on disposable PostgreSQL."""
import hashlib
import json
import os
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.financial_data import (
    FinancialMetricLineage,
    FinancialMetricResult,
    FinancialMetricRun,
)
from app.services.financial_data.sec_company_facts import SECCompanyFactsImportService
from app.services.metrics.persistence import FinancialMetricsService

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


class FixtureSECClient:
    """Deterministic SEC-shaped response; the test never calls the public SEC API."""

    COMPANY_FACTS_URL = "https://example.test/api/xbrl/companyfacts/CIK{cik}.json"

    async def company_facts(self, cik: str):
        facts = {
            "RevenueFromContractWithCustomerExcludingAssessedTax": "1000",
            "GrossProfit": "600",
            "OperatingIncomeLoss": "200",
            "NetIncomeLoss": "150",
            "NetCashProvidedByUsedInOperatingActivities": "180",
            "PaymentsToAcquirePropertyPlantAndEquipment": "50",
        }
        us_gaap = {}
        for tag, value in facts.items():
            us_gaap[tag] = {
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
        payload = {"facts": {"us-gaap": us_gaap}}
        raw_text = json.dumps(payload, sort_keys=True)
        return payload, raw_text, hashlib.sha256(raw_text.encode("utf-8")).hexdigest()


@pytest.mark.asyncio
async def test_sec_import_flows_into_versioned_metrics_with_fact_lineage():
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    company_id = uuid4()
    cik = str(uuid4().int % 10_000_000_000).zfill(10)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(
                "INSERT INTO companies (id, legal_name, status, created_at, updated_at) "
                "VALUES (:id, 'SEC-to-metrics synthetic company', 'ACTIVE', now(), now())"
            ), {"id": company_id})

        async with factory() as session:
            imported = await SECCompanyFactsImportService(FixtureSECClient()).import_company(
                session, company_id=company_id, cik=cik
            )
            assert imported["imported_facts"] == 6
            assert imported["normalized_facts"] == 6
            assert imported["skipped_observations"] == 0

            result = await FinancialMetricsService().calculate_annual(
                session, company_id=company_id, fiscal_year=2024
            )
            await session.commit()

        assert result["status"] == "COMPLETED"
        assert result["engine_version"] == "financial-metrics-v1.1"
        assert result["resolution_policy"] == "LATEST_RESTATED"
        metrics = {item["metric_id"]: item for item in result["metrics"]}
        expected = {
            "FIN.GROSS_MARGIN": Decimal("0.6"),
            "FIN.OPERATING_MARGIN": Decimal("0.2"),
            "FIN.NET_MARGIN": Decimal("0.15"),
            "FIN.OCF_MARGIN": Decimal("0.18"),
            "FIN.FCF": Decimal(130),
            "FIN.FCF_MARGIN": Decimal("0.13"),
        }
        for metric_id, expected_value in expected.items():
            assert metrics[metric_id]["status"] == "CALCULATED"
            assert Decimal(metrics[metric_id]["value"]) == expected_value
        assert metrics["FIN.REVENUE_GROWTH"]["status"] == "UNAVAILABLE"

        async with factory() as session:
            run = await session.get(FinancialMetricRun, result["run_id"])
            assert run is not None
            persisted = list((await session.scalars(
                select(FinancialMetricResult).where(
                    FinancialMetricResult.run_id == run.id
                )
            )).all())
            fcf_result = next(row for row in persisted if row.metric_id == "FIN.FCF")
            lineage = list((await session.scalars(
                select(FinancialMetricLineage).where(
                    FinancialMetricLineage.result_id == fcf_result.id
                )
            )).all())
            assert len(persisted) == 7
            assert len(lineage) == 2

            source_rows = await session.execute(text(
                "SELECT f.metric_id, f.value FROM financial_metric_lineage l "
                "JOIN normalized_financial_facts n ON n.id = l.normalized_fact_id "
                "JOIN financial_facts f ON f.id = n.source_fact_id "
                "WHERE l.result_id = :result_id"
            ), {"result_id": fcf_result.id})
            source_facts = {(row.metric_id, Decimal(row.value)) for row in source_rows}
            assert source_facts == {
                ("FIN.OCF", Decimal(180)),
                ("FIN.CAPEX", Decimal(50)),
            }
    finally:
        # Source facts are append-only; CI provisions a disposable PostgreSQL database.
        await engine.dispose()
