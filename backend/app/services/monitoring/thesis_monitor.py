"""Durable job handler for deterministic thesis monitoring."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.financial_data import FinancialMetricResult, FinancialMetricRun
from app.models.thesis import InvestmentThesis, InvestmentThesisEvent, InvestmentThesisVersion
from app.models.thesis_alert import InvestmentThesisAlert, InvestmentThesisAlertEvent
from app.models.thesis_monitoring_job import ThesisMonitoringJob
from app.services.monitoring.notifications import create_in_app_alert_notifications
from app.services.thesis.evaluation import evaluate_thesis_assumptions, material_change

MATERIAL_CHANGE_PERCENT = Decimal(20)


class MonitoringJobError(Exception):
    """A safe, machine-classifiable monitoring job failure."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


async def process_thesis_monitoring_job(session: AsyncSession, job_id: UUID) -> dict:
    """Process one claimed job in a caller-owned transaction.

    The caller must commit this transaction independently from the queue claim and
    queue completion. A job is bound to its immutable thesis version and tenant.
    """
    job = await session.get(ThesisMonitoringJob, job_id)
    if job is None or job.job_type != "THESIS_MONITOR":
        raise MonitoringJobError("job_not_found")

    thesis = await session.scalar(select(InvestmentThesis).where(
        InvestmentThesis.id == job.thesis_id,
        InvestmentThesis.company_id == job.company_id,
    ))
    if thesis is None:
        raise MonitoringJobError("thesis_not_found")

    version = await session.scalar(select(InvestmentThesisVersion).where(
        InvestmentThesisVersion.id == job.version_id,
        InvestmentThesisVersion.thesis_id == thesis.id,
    ))
    if version is None:
        raise MonitoringJobError("thesis_version_not_found")

    run_stmt = select(FinancialMetricRun).where(
        FinancialMetricRun.company_id == job.company_id
    )
    if job.metric_run_id is not None:
        run_stmt = run_stmt.where(FinancialMetricRun.id == job.metric_run_id)
    run = await session.scalar(
        run_stmt.order_by(
            FinancialMetricRun.fiscal_year.desc(),
            FinancialMetricRun.created_at.desc(),
            FinancialMetricRun.id.desc(),
        ).limit(1)
    )
    if run is None:
        raise MonitoringJobError("metric_run_not_found")

    rows = list((await session.scalars(select(FinancialMetricResult).where(
        FinancialMetricResult.run_id == run.id,
        FinancialMetricResult.company_id == job.company_id,
    ))).all())
    metrics = [{
        "metric_id": row.metric_id,
        "value": str(row.value) if row.value is not None else None,
        "unit": row.unit,
        "status": row.status,
    } for row in rows]
    evaluation = evaluate_thesis_assumptions(
        assumptions=version.assumptions, metrics=metrics, fiscal_year=run.fiscal_year,
    )

    previous = await session.scalar(select(FinancialMetricRun).where(
        FinancialMetricRun.company_id == job.company_id,
        FinancialMetricRun.fiscal_year < run.fiscal_year,
    ).order_by(
        FinancialMetricRun.fiscal_year.desc(),
        FinancialMetricRun.created_at.desc(),
        FinancialMetricRun.id.desc(),
    ).limit(1))
    previous_by_metric = {}
    if previous is not None:
        previous_rows = list((await session.scalars(select(FinancialMetricResult).where(
            FinancialMetricResult.run_id == previous.id,
            FinancialMetricResult.company_id == job.company_id,
        ))).all())
        previous_by_metric = {
            row.metric_id: row for row in previous_rows
            if row.status == "CALCULATED" and row.value is not None
        }
    current_by_metric = {
        row.metric_id: row for row in rows
        if row.status == "CALCULATED" and row.value is not None
    }

    created_ids = []
    notifications_created = 0
    now = datetime.now(UTC)
    for item in evaluation["assumption_evaluations"]:
        detected = (
            [("THRESHOLD_BREACH", {"evaluation": item})]
            if item["status"] == "BREACH_CANDIDATE" else []
        )
        current = current_by_metric.get(item["metric_id"])
        prior = previous_by_metric.get(item["metric_id"])
        if current is not None and prior is not None and str(current.unit) == str(prior.unit):
            change = material_change(
                prior.value, current.value, threshold_percent=MATERIAL_CHANGE_PERCENT,
            )
            if change:
                detected.append(("MATERIAL_CHANGE", {
                    **change, "unit": str(current.unit),
                    "previous_metric_run_id": str(previous.id),
                }))

        for alert_type, details in detected:
            # The unique detection key is the final concurrency guard. A
            # preflight SELECT alone is racy when multiple workers process the
            # same thesis and metric run at the same time.
            alert_id = await session.scalar(
                insert(InvestmentThesisAlert)
                .values(
                    thesis_id=thesis.id, version_id=version.id,
                    assumption_id=item["assumption_id"], metric_run_id=run.id,
                    alert_type=alert_type, status="PENDING",
                    summary=(
                        "Potential quantitative assumption breach"
                        if alert_type == "THRESHOLD_BREACH"
                        else "Material quantitative metric change"
                    ),
                    details=details, created_at=now, updated_at=now,
                )
                .on_conflict_do_nothing(
                    constraint="uq_thesis_alert_detection",
                )
                .returning(InvestmentThesisAlert.id)
            )
            if alert_id is None:
                continue
            # Emit the initial alert event only for the transaction that
            # actually inserted the alert.
            session.add(InvestmentThesisAlertEvent(
                alert_id=alert_id, from_status=None, to_status="PENDING",
                actor_user_id=None,
                comment="Detected deterministically by the monitoring worker; analyst review required.",
                created_at=now,
            ))
            created_ids.append(str(alert_id))
            notifications_created += await create_in_app_alert_notifications(
                session, company_id=job.company_id, thesis_id=thesis.id, alert_id=alert_id,
            )

    session.add(InvestmentThesisEvent(
        thesis_id=thesis.id, version_id=version.id,
        event_type="DETERMINISTIC_MONITORING",
        decision="ALERTS_CREATED" if created_ids else "NO_NEW_ALERTS",
        payload={
            "metric_run_id": str(run.id), "fiscal_year": run.fiscal_year,
            "created_alert_ids": created_ids, "automatic_invalidation": False,
            "materiality_percent": str(MATERIAL_CHANGE_PERCENT),
            "source": "durable_monitoring_worker",
        },
        actor_user_id=None, created_at=now,
    ))
    await session.flush()
    return {
        "thesis_id": str(thesis.id), "metric_run_id": str(run.id),
        "fiscal_year": run.fiscal_year, "created_alerts": len(created_ids),
        "notifications_created": notifications_created,
        "automatic_invalidation": False,
    }
