from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import require_company_access
from app.domain.fact_resolution import ResolutionPolicy
from app.models.financial_data import FinancialMetricResult, FinancialMetricRun
from app.models.identity import Company
from app.platform.database.session import get_db_session
from app.services.financial_data.quarter_derivation import FinancialQuarterDerivationService
from app.services.metrics.evolution import (
    build_financial_evolution,
    select_compatible_metric_runs,
)
from app.services.metrics.persistence import FinancialMetricsService

router = APIRouter(tags=["financial-metrics"], dependencies=[Depends(require_company_access)])


@router.post("/metrics/companies/{company_id}/annual/{fiscal_year}")
async def calculate_company_annual_metrics(
    company_id: UUID,
    fiscal_year: int,
    policy: ResolutionPolicy = Query(default=ResolutionPolicy.LATEST_RESTATED),
    as_known_at: date | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    if fiscal_year < 1900 or fiscal_year > 2200:
        raise HTTPException(status_code=422, detail="Invalid fiscal year")
    if await session.get(Company, company_id) is None:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        result = await FinancialMetricsService().calculate_annual(
            session, company_id=company_id, fiscal_year=fiscal_year,
            policy=policy, as_known_at=as_known_at,
        )
        await session.commit()
        return result
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        await session.rollback()
        raise


@router.get("/metrics/companies/{company_id}/annual/{fiscal_year}/history")
async def get_company_annual_metrics(
    company_id: UUID, fiscal_year: int,
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    runs = list((await session.scalars(select(FinancialMetricRun).where(
        FinancialMetricRun.company_id == company_id,
        FinancialMetricRun.fiscal_year == fiscal_year,
    ).order_by(FinancialMetricRun.created_at.desc()))).all())
    if not runs:
        return {"company_id": str(company_id), "fiscal_year": fiscal_year, "runs": []}
    results = list((await session.scalars(select(FinancialMetricResult).where(
        FinancialMetricResult.run_id == runs[0].id
    ).order_by(FinancialMetricResult.metric_id))).all())
    return {
        "company_id": str(company_id), "fiscal_year": fiscal_year,
        "run_id": str(runs[0].id), "engine_version": runs[0].engine_version,
        "resolution_policy": runs[0].resolution_policy, "status": runs[0].status,
        "metrics": [{"metric_id": r.metric_id, "value": str(r.value) if r.value is not None else None,
                     "unit": r.unit, "status": r.status, "reason": r.reason} for r in results],
    }


@router.post("/metrics/companies/{company_id}/derive-quarters/{fiscal_year}")
async def derive_company_quarters(
    company_id: UUID, fiscal_year: int,
    as_known_at: date | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    if await session.get(Company, company_id) is None:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        result = await FinancialQuarterDerivationService().derive_company_year(
            session, company_id=company_id, fiscal_year=fiscal_year,
            as_known_at=as_known_at,
        )
        await session.commit()
        return result
    except Exception:
        await session.rollback()
        raise


@router.get("/metrics/companies/{company_id}/evolution")
async def get_company_financial_evolution(
    company_id: UUID,
    from_fiscal_year: int = Query(..., ge=1900, le=2200),
    to_fiscal_year: int = Query(..., ge=1900, le=2200),
    materiality_threshold_pct: Decimal = Query(default=Decimal(10), gt=0, le=1000),
    resolution_policy: ResolutionPolicy = Query(default=ResolutionPolicy.LATEST_RESTATED),
    as_known_at: date | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Compare annual runs created under the same point-in-time and engine policy."""
    if from_fiscal_year >= to_fiscal_year:
        raise HTTPException(status_code=422, detail="from_fiscal_year must be earlier than to_fiscal_year")
    if to_fiscal_year - from_fiscal_year > 15:
        raise HTTPException(status_code=422, detail="Fiscal year comparison window cannot exceed 15 years")
    if resolution_policy == ResolutionPolicy.AS_KNOWN_AT and as_known_at is None:
        raise HTTPException(status_code=422, detail="AS_KNOWN_AT requires as_known_at")
    if await session.get(Company, company_id) is None:
        raise HTTPException(status_code=404, detail="Company not found")

    years = [from_fiscal_year, to_fiscal_year]
    stmt = select(FinancialMetricRun).where(
        FinancialMetricRun.company_id == company_id,
        FinancialMetricRun.fiscal_year.in_(years),
        FinancialMetricRun.resolution_policy == resolution_policy.value,
    )
    if as_known_at is None:
        stmt = stmt.where(FinancialMetricRun.as_known_at.is_(None))
    else:
        stmt = stmt.where(FinancialMetricRun.as_known_at == as_known_at)
    runs = list((await session.scalars(
        stmt.order_by(
            FinancialMetricRun.fiscal_year,
            FinancialMetricRun.created_at.desc(),
            FinancialMetricRun.id.desc(),
        )
    )).all())

    selected = select_compatible_metric_runs(
        runs,
        from_fiscal_year=from_fiscal_year,
        to_fiscal_year=to_fiscal_year,
        resolution_policy=resolution_policy.value,
        as_known_at=as_known_at,
    )
    if selected is None:
        available_years = sorted({run.fiscal_year for run in runs})
        missing = [year for year in years if year not in available_years]
        engine_versions = {
            str(year): sorted({
                run.engine_version for run in runs if run.fiscal_year == year
            })
            for year in years
        }
        return {
            "company_id": str(company_id),
            "comparison": {"from_fiscal_year": from_fiscal_year, "to_fiscal_year": to_fiscal_year},
            "resolution_policy": resolution_policy.value,
            "as_known_at": as_known_at.isoformat() if as_known_at else None,
            "status": "INSUFFICIENT_DATA" if missing else "INCOMPATIBLE_RUNS",
            "missing_fiscal_years": missing,
            "available_fiscal_years": available_years,
            "available_engine_versions": engine_versions,
            "analyst_review_required": True,
        }

    previous_run, current_run = selected
    selected_runs = {
        from_fiscal_year: previous_run,
        to_fiscal_year: current_run,
    }
    metrics_by_year = {year: [] for year in years}
    for year, run in selected_runs.items():
        results = list((await session.scalars(
            select(FinancialMetricResult)
            .where(FinancialMetricResult.run_id == run.id)
            .order_by(FinancialMetricResult.metric_id)
        )).all())
        metrics_by_year[year] = [
            {"metric_id": item.metric_id,
             "value": str(item.value) if item.value is not None else None,
             "unit": item.unit, "status": item.status, "reason": item.reason}
            for item in results
        ]

    result = build_financial_evolution(
        company_id=str(company_id),
        from_fiscal_year=from_fiscal_year,
        to_fiscal_year=to_fiscal_year,
        previous_metrics=metrics_by_year[from_fiscal_year],
        current_metrics=metrics_by_year[to_fiscal_year],
        threshold_pct=materiality_threshold_pct,
    )
    result["status"] = "COMPLETED"
    result["resolution_policy"] = resolution_policy.value
    result["as_known_at"] = as_known_at.isoformat() if as_known_at else None
    result["metric_runs"] = {
        str(year): {
            "run_id": str(run.id),
            "engine_version": run.engine_version,
            "resolution_policy": run.resolution_policy,
            "as_known_at": run.as_known_at.isoformat() if run.as_known_at else None,
            "status": run.status,
            "created_at": run.created_at.isoformat(),
        }
        for year, run in selected_runs.items()
    }
    return result
