"""Bounded, tenant-scoped reconciliation for thesis monitoring jobs."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financial_data import FinancialMetricRun
from app.models.thesis import InvestmentThesis, InvestmentThesisVersion
from app.services.monitoring.job_queue import enqueue_monitoring_job


async def reconcile_company_monitoring_jobs(
    session: AsyncSession,
    *,
    company_id: UUID,
    metric_run_id: UUID | None = None,
    limit: int = 100,
) -> dict:
    """Ensure the latest metric run has one queue item per active current thesis.

    The caller owns the transaction and must schedule this per company. The
    bounded query deliberately avoids a cross-tenant scan. Its idempotency key
    is identical to the normal metrics producer, so the sweep repairs missing
    enqueues without duplicating already queued or completed work.
    """
    if limit < 1 or limit > 500:
        raise ValueError("limit must be between 1 and 500")

    run_stmt = select(FinancialMetricRun).where(
        FinancialMetricRun.company_id == company_id,
    )
    if metric_run_id is not None:
        run_stmt = run_stmt.where(FinancialMetricRun.id == metric_run_id)
    run = await session.scalar(
        run_stmt.order_by(
            FinancialMetricRun.fiscal_year.desc(),
            FinancialMetricRun.created_at.desc(),
            FinancialMetricRun.id.desc(),
        ).limit(1)
    )
    if run is None:
        if metric_run_id is not None:
            raise ValueError("metric run does not belong to the supplied company")
        return {
            "company_id": str(company_id),
            "metric_run_id": None,
            "theses_scanned": 0,
            "jobs_enqueued": 0,
        }

    active_theses = await session.execute(
        select(InvestmentThesis.id, InvestmentThesisVersion.id)
        .join(
            InvestmentThesisVersion,
            InvestmentThesisVersion.thesis_id == InvestmentThesis.id,
        )
        .where(
            InvestmentThesis.company_id == company_id,
            InvestmentThesis.status == "ACTIVE",
            InvestmentThesisVersion.version_number
            == InvestmentThesis.current_version_number,
        )
        .order_by(InvestmentThesis.id)
        .limit(limit)
    )
    rows = active_theses.all()
    enqueued = 0
    for thesis_id, version_id in rows:
        job_id = await enqueue_monitoring_job(
            session,
            company_id=company_id,
            thesis_id=thesis_id,
            version_id=version_id,
            metric_run_id=run.id,
            idempotency_key=f"metric-run:{run.id}:version:{version_id}",
        )
        if job_id is not None:
            enqueued += 1

    return {
        "company_id": str(company_id),
        "metric_run_id": str(run.id),
        "theses_scanned": len(rows),
        "jobs_enqueued": enqueued,
    }
