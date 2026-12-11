"""Opt-in PostgreSQL contract checks for durable thesis monitoring jobs.

Use only a disposable TEST_DATABASE_URL migrated to Alembic head.
"""
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


@pytest.mark.asyncio
async def test_thesis_monitoring_jobs_schema_is_at_head_and_has_required_constraints() -> None:
    engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
            columns = set(await connection.scalars(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'thesis_monitoring_jobs'"
            )))
            indexes = set(await connection.scalars(text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
            )))
            constraints = set(await connection.scalars(text(
                "SELECT constraint_name FROM information_schema.table_constraints "
                "WHERE table_schema = current_schema() AND table_name = 'thesis_monitoring_jobs'"
            )))
        assert revision == "0026_thesis_monitoring_jobs"
        assert {
            "company_id", "thesis_id", "version_id", "metric_run_id",
            "idempotency_key", "status", "attempts", "max_attempts",
            "available_at", "locked_by", "lease_expires_at",
        }.issubset(columns)
        assert {
            "ix_thesis_monitoring_jobs_queue",
            "ix_thesis_monitoring_jobs_tenant_thesis",
            "ix_thesis_monitoring_jobs_expired_lease",
        }.issubset(indexes)
        assert {
            "uq_thesis_monitoring_jobs_thesis_idempotency",
            "ck_thesis_monitoring_jobs_type",
            "ck_thesis_monitoring_jobs_status",
            "ck_thesis_monitoring_jobs_attempts",
            "ck_thesis_monitoring_jobs_lease",
            "ck_thesis_monitoring_jobs_completed",
        }.issubset(constraints)
    finally:
        await engine.dispose()
