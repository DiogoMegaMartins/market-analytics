"""PostgreSQL-backed queue primitives for thesis monitoring.

Callers own transaction boundaries. In particular, a worker must commit a successful
claim before executing the handler and must complete/fail the job in a new transaction.
"""
from __future__ import annotations

import json
import random
import re
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import CompanyMembership
from app.models.financial_data import FinancialMetricRun
from app.models.thesis import InvestmentThesis, InvestmentThesisVersion
from app.models.thesis_monitoring_job import ThesisMonitoringJob

DEFAULT_MAX_ATTEMPTS = 8
DEFAULT_LEASE_SECONDS = 300
DEFAULT_RETRY_BASE_SECONDS = 5
DEFAULT_RETRY_MAX_SECONDS = 900


async def enqueue_monitoring_job(
    session: AsyncSession,
    *,
    company_id: UUID,
    thesis_id: UUID,
    version_id: UUID,
    idempotency_key: str,
    metric_run_id: UUID | None = None,
    requested_by_user_id: UUID | None = None,
    payload: dict[str, Any] | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> UUID | None:
    """Insert a durable job; return None when its idempotency key already exists.

    The caller should enqueue in the same transaction as the event that requires
    monitoring, then commit that transaction before acknowledging the event.
    """
    if not idempotency_key or len(idempotency_key) > 200:
        raise ValueError("idempotency_key must contain 1..200 characters")
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    if payload is not None and not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    try:
        payload_size = len(json.dumps(payload or {}, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise ValueError("payload must contain JSON-serializable values") from exc
    if payload_size > 16 * 1024:
        raise ValueError("payload must not exceed 16 KiB")

    thesis_version_exists = await session.scalar(
        select(InvestmentThesis.id)
        .join(InvestmentThesisVersion, InvestmentThesisVersion.thesis_id == InvestmentThesis.id)
        .where(
            InvestmentThesis.id == thesis_id,
            InvestmentThesis.company_id == company_id,
            InvestmentThesisVersion.id == version_id,
        )
    )
    if thesis_version_exists is None:
        raise ValueError("thesis version does not belong to the supplied company and thesis")

    if requested_by_user_id is not None:
        membership_exists = await session.scalar(
            select(CompanyMembership.id).where(
                CompanyMembership.user_id == requested_by_user_id,
                CompanyMembership.company_id == company_id,
            )
        )
        if membership_exists is None:
            raise ValueError("requesting user is not a member of the supplied company")

    if metric_run_id is not None:
        metric_run_exists = await session.scalar(
            select(FinancialMetricRun.id).where(
                FinancialMetricRun.id == metric_run_id,
                FinancialMetricRun.company_id == company_id,
            )
        )
        if metric_run_exists is None:
            raise ValueError("metric run does not belong to the supplied company")

    statement = (
        insert(ThesisMonitoringJob)
        .values(
            job_type="THESIS_MONITOR",
            status="PENDING",
            company_id=company_id,
            thesis_id=thesis_id,
            version_id=version_id,
            metric_run_id=metric_run_id,
            requested_by_user_id=requested_by_user_id,
            idempotency_key=idempotency_key,
            payload=payload or {},
            max_attempts=max_attempts,
        )
        .on_conflict_do_nothing(
            index_elements=[
                ThesisMonitoringJob.company_id,
                ThesisMonitoringJob.thesis_id,
                ThesisMonitoringJob.idempotency_key,
            ]
        )
        .returning(ThesisMonitoringJob.id)
    )
    return await session.scalar(statement)


async def claim_next_monitoring_job(
    session: AsyncSession,
    *,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> ThesisMonitoringJob | None:
    """Atomically claim one due job, skipping rows held by other workers.

    Expired leases are eligible for reclaim. Jobs that exhausted their attempts
    while their worker was lost are moved to DEAD before selecting new work.
    """
    if not worker_id or len(worker_id) > 120:
        raise ValueError("worker_id must contain 1..120 characters")
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")

    now = func.now()
    await session.execute(
        update(ThesisMonitoringJob)
        .where(
            ThesisMonitoringJob.status == "PROCESSING",
            ThesisMonitoringJob.lease_expires_at <= now,
            ThesisMonitoringJob.attempts >= ThesisMonitoringJob.max_attempts,
        )
        .values(
            status="DEAD",
            locked_by=None,
            locked_at=None,
            lease_expires_at=None,
            last_error="lease_expired_attempts_exhausted",
            updated_at=now,
        )
    )

    eligible = or_(
        and_(
            ThesisMonitoringJob.status.in_(["PENDING", "RETRY"]),
            ThesisMonitoringJob.available_at <= now,
            ThesisMonitoringJob.attempts < ThesisMonitoringJob.max_attempts,
        ),
        and_(
            ThesisMonitoringJob.status == "PROCESSING",
            ThesisMonitoringJob.lease_expires_at <= now,
            ThesisMonitoringJob.attempts < ThesisMonitoringJob.max_attempts,
        ),
    )
    job = await session.scalar(
        select(ThesisMonitoringJob)
        .where(eligible)
        .order_by(ThesisMonitoringJob.available_at, ThesisMonitoringJob.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None

    job.status = "PROCESSING"
    job.attempts += 1
    job.locked_by = worker_id
    job.locked_at = now
    job.lease_expires_at = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, lease_seconds)
    job.updated_at = now
    await session.flush()
    return job


async def renew_monitoring_job_lease(
    session: AsyncSession,
    *,
    job_id: UUID,
    worker_id: str,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Extend a live lease only while this worker still owns the job."""
    if not worker_id or len(worker_id) > 120:
        raise ValueError("worker_id must contain 1..120 characters")
    if lease_seconds < 1:
        raise ValueError("lease_seconds must be positive")
    result = await session.execute(
        update(ThesisMonitoringJob)
        .where(
            ThesisMonitoringJob.id == job_id,
            ThesisMonitoringJob.status == "PROCESSING",
            ThesisMonitoringJob.locked_by == worker_id,
            ThesisMonitoringJob.lease_expires_at > func.now(),
        )
        .values(
            lease_expires_at=func.now() + func.make_interval(0, 0, 0, 0, 0, 0, lease_seconds),
            updated_at=func.now(),
        )
    )
    return bool(result.rowcount)


async def complete_monitoring_job(
    session: AsyncSession,
    *,
    job_id: UUID,
    worker_id: str,
) -> bool:
    """Complete only a job still leased by this worker."""
    result = await session.execute(
        update(ThesisMonitoringJob)
        .where(
            ThesisMonitoringJob.id == job_id,
            ThesisMonitoringJob.status == "PROCESSING",
            ThesisMonitoringJob.locked_by == worker_id,
            ThesisMonitoringJob.lease_expires_at > func.now(),
        )
        .values(
            status="COMPLETED",
            completed_at=func.now(),
            locked_by=None,
            locked_at=None,
            lease_expires_at=None,
            updated_at=func.now(),
        )
    )
    return bool(result.rowcount)


def sanitize_monitoring_error_code(error_code: str) -> str:
    """Keep only short, low-risk machine-readable error identifiers."""
    candidate = error_code.strip().lower()
    return candidate if re.fullmatch(r"[a-z0-9_.-]{1,160}", candidate) else "handler_error"


async def fail_monitoring_job(
    session: AsyncSession,
    *,
    job_id: UUID,
    worker_id: str,
    error_code: str,
    retry_base_seconds: int = DEFAULT_RETRY_BASE_SECONDS,
    retry_max_seconds: int = DEFAULT_RETRY_MAX_SECONDS,
) -> bool:
    """Retry with bounded exponential backoff and jitter, or dead-letter the job.

    Attempts and limits are read under a row lock; callers cannot accidentally
    dead-letter a job by passing stale counters. Persist only a sanitized code.
    """
    if retry_base_seconds < 0 or retry_max_seconds < retry_base_seconds:
        raise ValueError("retry bounds are invalid")

    job = await session.scalar(
        select(ThesisMonitoringJob)
        .where(
            ThesisMonitoringJob.id == job_id,
            ThesisMonitoringJob.status == "PROCESSING",
            ThesisMonitoringJob.locked_by == worker_id,
            ThesisMonitoringJob.lease_expires_at > func.now(),
        )
        .with_for_update()
    )
    if job is None:
        return False

    attempts = job.attempts
    terminal = attempts >= job.max_attempts
    delay = min(retry_base_seconds * (2 ** min(attempts - 1, 30)), retry_max_seconds)
    delay = int(delay * random.uniform(0.75, 1.25))
    safe_error_code = sanitize_monitoring_error_code(error_code)
    job.status = "DEAD" if terminal else "RETRY"
    job.available_at = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, delay)
    job.locked_by = None
    job.locked_at = None
    job.lease_expires_at = None
    job.last_error = safe_error_code
    job.updated_at = func.now()
    await session.flush()
    return True
